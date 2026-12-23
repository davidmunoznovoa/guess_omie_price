from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from mamba import description, it

from guess_omie_price.cli import fetch_omie
from guess_omie_price.sources.http import SourceError
from guess_omie_price.sources.omie import (CATALOG_PARAMS, CATALOG_URL, DOWNLOAD_URL, OmieSource, daily_price,
                                           delivery_intervals, parse_marginalpdbc, stored_day)
from guess_omie_price.storage.sqlite import SQLiteStore

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'omie'
CAPTURE = datetime(2026, 12, 22, 15, tzinfo=UTC)
MADRID = ZoneInfo('Europe/Madrid')
CASES = [('20241027', 25), ('20250329', 24), ('20250330', 23),
         ('20251001', 96), ('20251026', 100), ('20260329', 92)]


def fixture(key):
    day = datetime.strptime(key, '%Y%m%d').date()
    return day, (FIXTURES / f'marginalpdbc_{key}.1').read_bytes()


def synthetic(day, pt=-5.0, es=42.0):
    return ('MARGINALPDBC;\n' + ''.join(
        f'{day:%Y;%m;%d};{i};{pt};{es};\n'
        for i in range(1, len(delivery_intervals(day)) + 1)) + '*\n').encode()


def reject(fn):
    try:
        fn()
    except (SourceError, ValueError):
        return
    raise AssertionError('Expected validation error')


with description('OMIE data source'):
    with it('parses all six real delivery-day fixtures with exact UTC coverage'):
        for key, n in CASES:
            day, content = fixture(key)
            rows = parse_marginalpdbc(content, day, CAPTURE)
            assert len(rows) == 2 * n
            for zone in ('ES', 'PT'):
                prices = [r for r in rows if r.zone == zone]
                assert len(prices) == n
                assert prices[0].delivery_start.astimezone(MADRID).date() == day
                assert prices[-1].delivery_end.astimezone(MADRID).date() == day + timedelta(days=1)
                assert all(a.delivery_end == b.delivery_start for a, b in zip(prices, prices[1:]))
                assert all(r.delivery_start.tzinfo is UTC and r.published_at is None for r in prices)
                assert all(r.delivery_end - r.delivery_start == timedelta(minutes=15 if day >= date(2025, 10, 1) else 60) for r in prices)

    with it('preserves the known first four prices of the first quarter-hour day'):
        day, content = fixture('20251001')
        rows = parse_marginalpdbc(content, day, CAPTURE)
        assert [r.value for r in rows if r.zone == 'ES'][:4] == [105.1, 104.24, 102.28, 102.0]

    with it('distinguishes the repeated local hour and skips the missing one'):
        for key, n in [('20241027', 2), ('20251026', 8), ('20250330', 0), ('20260329', 0)]:
            day, content = fixture(key)
            rows = parse_marginalpdbc(content, day, CAPTURE)
            repeated = [r.delivery_start.astimezone(MADRID) for r in rows
                        if r.zone == 'ES' and r.delivery_start.astimezone(MADRID).hour == 2]
            assert len(repeated) == n
            if n:
                assert {r.fold for r in repeated} == {0, 1}

    with it('maps Portugal before Spain and accepts negative prices'):
        day = date(2025, 10, 1)
        rows = parse_marginalpdbc(synthetic(day), day, CAPTURE)
        assert rows[0].zone == 'PT' and rows[0].value == -5
        assert rows[1].zone == 'ES' and rows[1].value == 42

    with it('rejects HTML and invalid or missing terminators'):
        day = date(2025, 10, 1)
        for content in (b'<html>not found</html>', synthetic(day)[:-2], b''):
            reject(lambda: parse_marginalpdbc(content, day, CAPTURE))

    with it('rejects missing, duplicate and out-of-order periods'):
        day = date(2025, 10, 1)
        lines = synthetic(day).splitlines()
        for bad in (lines[:3] + lines[4:], lines[:3] + [lines[2]] + lines[4:],
                    lines[:2] + [lines[3], lines[2]] + lines[4:]):
            reject(lambda: parse_marginalpdbc(b'\n'.join(bad), day, CAPTURE))

    with it('rejects wrong dates and nonfinite or malformed prices'):
        day = date(2025, 10, 1)
        data = synthetic(day)
        for content in (data.replace(b'2025;10;01;', b'2025;10;02;', 1),
                        data.replace(b'-5.0;', b'NaN;', 1),
                        data.replace(b'42.0;', b'bad;', 1)):
            reject(lambda: parse_marginalpdbc(content, day, CAPTURE))

    with it('calculates the arithmetic mean only for a complete zone and date'):
        day = date(2025, 10, 1)
        data = synthetic(day).replace(b'42.0;', b'138.0;', 1)
        rows = [r for r in parse_marginalpdbc(data, day, CAPTURE) if r.zone == 'ES']
        assert daily_price(rows, day, 'ES') == 43
        reject(lambda: daily_price(rows[:-1], day, 'ES'))
        reject(lambda: daily_price(rows[:-1] + [rows[0]], day, 'ES'))
        reject(lambda: daily_price(rows, day, 'PT'))

    with it('uses the public endpoint and inclusive delivery dates'):
        day = date(2025, 10, 1)
        client = Mock()
        client.get.side_effect = [Mock(content=synthetic(day)), Mock(content=synthetic(day + timedelta(days=1)))]
        rows = list(OmieSource(client).fetch(day, day + timedelta(days=1)))
        assert len(rows) == 384
        assert client.get.call_args_list[0].kwargs['params'] == {'parents': 'marginalpdbc', 'filename': 'marginalpdbc_20251001.1'}
        assert client.get.call_args_list[0].args == (DOWNLOAD_URL,)
        assert client.get.call_args_list[1].kwargs['params']['filename'] == 'marginalpdbc_20251002.1'
        reject(lambda: list(OmieSource(client).fetch(day, day - timedelta(days=1))))

    with it('discovers the listed revision for 2023-05-28 after a 404'):
        day = date(2023, 5, 28)
        client = Mock()
        listing = ('<a>marginalpdbc_20230529.1</a>'
                   '<a href="?filename=marginalpdbc_20230528.2">marginalpdbc_20230528.2</a>'
                   '<a>marginalpdbc_20230527.1</a>')
        client.get.side_effect = [SourceError('not found', status_code=404),
                                  Mock(text=listing), Mock(content=synthetic(day))]
        rows = OmieSource(client).fetch_day(day)
        assert len(rows) == 48
        assert all(r.published_at is None for r in rows)
        calls = client.get.call_args_list
        assert calls[0].kwargs['params']['filename'] == 'marginalpdbc_20230528.1'
        assert calls[1].args == (CATALOG_URL,) and calls[1].kwargs['params'] == CATALOG_PARAMS
        assert calls[2].args == (DOWNLOAD_URL,)
        assert calls[2].kwargs['params']['filename'] == 'marginalpdbc_20230528.2'

    with it('selects the highest numeric listed revision only for the requested date'):
        day = date(2023, 5, 28)
        client = Mock()
        listing = ('marginalpdbc_20230528.2 marginalpdbc_20230528.10 '
                   'marginalpdbc_20230528.3 marginalpdbc_20230529.12 '
                   'marginalpdbc_20230528.99.backup marginalpdbc_20230528.98-old')
        client.get.side_effect = [SourceError('not found', status_code=404),
                                  Mock(text=listing), Mock(content=synthetic(day))]
        assert len(OmieSource(client).fetch_day(day)) == 48
        assert client.get.call_args.kwargs['params']['filename'] == 'marginalpdbc_20230528.10'

    with it('fails explicitly when a 404 has no listed revision for the requested date'):
        day = date(2023, 5, 28)
        client = Mock()
        client.get.side_effect = [SourceError('not found', status_code=404),
                                  Mock(text='marginalpdbc_20230527.2 marginalpdbc_20230528.1')]
        try:
            OmieSource(client).fetch_day(day)
        except SourceError as exc:
            assert exc.status_code == 404 and 'no revision found' in str(exc)
        else:
            raise AssertionError('Expected missing revision error')
        assert client.get.call_count == 2

    with it('does not search revisions after non-404 errors or invalid file contents'):
        day = date(2023, 5, 28)
        for status in (None, 403, 429, 500):
            client = Mock()
            client.get.side_effect = SourceError('failure', status_code=status)
            try:
                OmieSource(client).fetch_day(day)
            except SourceError as exc:
                assert exc.status_code == status
            else:
                raise AssertionError('Expected acquisition error')
            assert client.get.call_count == 1
        client = Mock()
        client.get.return_value = Mock(content=b'<html>invalid</html>')
        reject(lambda: OmieSource(client).fetch_day(day))
        assert client.get.call_count == 1

    with it('does not hide catalog failures or errors in a discovered revision'):
        day = date(2023, 5, 28)
        for status in (403, 404, 500):
            for responses in ([SourceError('not found', status_code=404),
                               SourceError('catalog failure', status_code=status)],
                              [SourceError('not found', status_code=404),
                               Mock(text='marginalpdbc_20230528.2'),
                               SourceError('revision failure', status_code=status)]):
                client = Mock()
                client.get.side_effect = responses
                try:
                    OmieSource(client).fetch_day(day)
                except SourceError as exc:
                    assert exc.status_code == status
                else:
                    raise AssertionError('Expected acquisition error')
                assert client.get.call_count == len(responses)
        client = Mock()
        client.get.side_effect = [SourceError('not found', status_code=404),
                                  Mock(text='marginalpdbc_20230528.2'),
                                  Mock(content=b'<html>invalid revision</html>')]
        reject(lambda: OmieSource(client).fetch_day(day))
        assert client.get.call_count == 3

    with it('persists both zones and limits as-of queries to delivery bounds'):
        day = date(2025, 10, 1)
        other = day + timedelta(days=1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            rows = parse_marginalpdbc(synthetic(day), day, CAPTURE)
            assert store.save(rows) == 192
            assert store.save(rows) == 0
            store.save(parse_marginalpdbc(synthetic(other), other, CAPTURE))
            assert len(stored_day(store, day, 'ES', CAPTURE)) == 96
            assert stored_day(store, day, 'ES', CAPTURE - timedelta(seconds=1)) == []
            assert daily_price(stored_day(store, day, 'PT', CAPTURE), day, 'PT') == -5

    with it('skips complete days and allows an explicit new capture'):
        day = date(2025, 10, 1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(parse_marginalpdbc(synthetic(day), day, CAPTURE))
            with patch('guess_omie_price.cli.datetime') as clock, patch('guess_omie_price.cli.OmieSource') as source:
                clock.now.return_value = CAPTURE + timedelta(days=1)
                source.return_value.fetch_day.return_value = parse_marginalpdbc(synthetic(day), day, CAPTURE + timedelta(hours=1))
                assert fetch_omie(store, day, day) == {'downloaded_days': 0, 'skipped_days': 1, 'inserted_versions': 0}
                source.return_value.fetch_day.assert_not_called()
                assert fetch_omie(store, day, day, refresh=True)['inserted_versions'] == 192
                assert store.status()[0]['versions'] == 192

    with it('keeps completed days after a failed download and can resume'):
        day = date(2025, 10, 1)
        other = day + timedelta(days=1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            with patch('guess_omie_price.cli.datetime') as clock, patch('guess_omie_price.cli.OmieSource') as source, patch('guess_omie_price.cli.time.sleep'):
                clock.now.return_value = CAPTURE
                source.return_value.fetch_day.side_effect = [parse_marginalpdbc(synthetic(day), day, CAPTURE), SourceError('unavailable')]
                reject(lambda: fetch_omie(store, day, other))
                assert len(stored_day(store, day, 'ES', CAPTURE)) == 96
                assert stored_day(store, other, 'ES', CAPTURE) == []
                source.return_value.fetch_day.side_effect = None
                source.return_value.fetch_day.return_value = parse_marginalpdbc(synthetic(other), other, CAPTURE)
                assert fetch_omie(store, day, other) == {'downloaded_days': 1, 'skipped_days': 1, 'inserted_versions': 192}
