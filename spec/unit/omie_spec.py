from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from mamba import description, it

from guess_omie_price.cli import fetch_omie
from guess_omie_price.sources.http import SourceError
from guess_omie_price.sources.omie import (CATALOG_PARAMS, CATALOG_URL, DOWNLOAD_URL, CatalogEntry, OmieSource, daily_price,
                                           delivery_intervals, parse_catalog, parse_marginalpdbc, stored_day)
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



def entry(day, revision=1):
    return CatalogEntry(day, revision, f'marginalpdbc_{day:%Y%m%d}.{revision}',
                        f'{day - timedelta(days=1)}T13:30:00')


def listing(*entries):
    return '<table>' + ''.join(
        f'<tr><td><a href="?filename={e.filename}">{e.filename}</a></td><td>2 KB</td>'
        f'<td>{datetime.fromisoformat(e.modified):%d/%m/%Y %H:%M:%S}</td></tr>'
        for e in entries) + '</table>'


def tagged(e, capture, es=42):
    return [replace(r, source_revision=e.revision, source_filename=e.filename,
                    source_catalog_modified_at=e.modified)
            for r in parse_marginalpdbc(synthetic(e.day, es=es), e.day, capture)]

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

    with it('loads one catalog and downloads all listed revisions in numeric order'):
        day = date(2025, 10, 1)
        other = day + timedelta(days=1)
        client = Mock()
        client.get.side_effect = [Mock(text=listing(entry(day, 10), entry(day), entry(other))),
                                  Mock(content=synthetic(day)), Mock(content=synthetic(day, es=99)),
                                  Mock(content=synthetic(other))]
        rows = list(OmieSource(client).fetch(day, other))
        assert len(rows) == 576
        assert [r.source_revision for r in rows[::192]] == [1, 10, 1]
        calls = client.get.call_args_list
        assert calls[0].args == (CATALOG_URL,) and calls[0].kwargs['params'] == CATALOG_PARAMS
        assert calls[1].args == (DOWNLOAD_URL,)
        assert [c.kwargs['params']['filename'] for c in calls[1:]] == [
            'marginalpdbc_20251001.1', 'marginalpdbc_20251001.10', 'marginalpdbc_20251002.1']
        assert all(r.published_at is None and r.source_updated_at is None for r in rows)
        assert rows[0].source_catalog_modified_at == entry(day).modified
        reject(lambda: list(OmieSource(client).fetch(day, day - timedelta(days=1))))

    with it('accepts a date with only revision two without probing revision one'):
        day = date(2023, 5, 28)
        client = Mock()
        client.get.side_effect = [Mock(text=listing(entry(day, 2))), Mock(content=synthetic(day))]
        rows = OmieSource(client).fetch_day(day)
        assert len(rows) == 48 and all(r.source_revision == 2 for r in rows)
        assert client.get.call_count == 2
        assert client.get.call_args.kwargs['params']['filename'] == 'marginalpdbc_20230528.2'

    with it('rejects empty, ambiguous and conflicting catalog rows'):
        day = date(2023, 5, 28)
        for html in ('<html>error</html>', '<tr><td>marginalpdbc_20230528.2</td></tr>',
                     listing(entry(day, 2), replace(entry(day, 2), modified='2023-05-28T15:00:00'))):
            reject(lambda: parse_catalog(html))
        assert parse_catalog(listing(entry(day, 2), entry(day, 2))) == {day: [entry(day, 2)]}

    with it('fails explicitly when the requested date is absent from the catalog'):
        day = date(2023, 5, 28)
        client = Mock()
        client.get.return_value = Mock(text=listing(entry(day - timedelta(days=1))))
        try:
            OmieSource(client).fetch_day(day)
        except SourceError as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError('Expected missing date error')
        assert client.get.call_count == 1

    with it('does not hide catalog or listed-file errors or invalid contents'):
        day = date(2023, 5, 28)
        for status in (None, 403, 404, 429, 500):
            for responses in ([SourceError('failure', status_code=status)],
                              [Mock(text=listing(entry(day))), SourceError('failure', status_code=status)]):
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
        client.get.side_effect = [Mock(text=listing(entry(day))), Mock(content=b'<html>invalid</html>')]
        reject(lambda: OmieSource(client).fetch_day(day))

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

    with it('reconciles legacy captures once and downloads only missing or changed revisions'):
        day = date(2025, 10, 1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(parse_marginalpdbc(synthetic(day), day, CAPTURE))
            with patch('guess_omie_price.cli.datetime') as clock, patch('guess_omie_price.cli.OmieSource') as source:
                clock.now.return_value = CAPTURE + timedelta(days=2)
                src = source.return_value
                one, two = entry(day), entry(day, 2)
                src.entries.return_value = [one]
                src.fetch_entry.side_effect = lambda e: tagged(e, CAPTURE + timedelta(hours=e.revision))
                assert fetch_omie(store, day, day)['inserted_versions'] == 192
                assert fetch_omie(store, day, day)['skipped_days'] == 1
                src.entries.return_value = [one, two]
                assert fetch_omie(store, day, day)['inserted_versions'] == 192
                assert src.fetch_entry.call_args.args == (two,)
                assert fetch_omie(store, day, day)['skipped_days'] == 1
                changed = replace(two, modified='2025-10-01T15:00:00')
                src.entries.return_value = [changed]
                src.fetch_entry.side_effect = lambda e: tagged(e, CAPTURE + timedelta(days=1))
                assert fetch_omie(store, day, day)['inserted_versions'] == 192
                assert src.fetch_entry.call_args.args == (changed,)
                assert fetch_omie(store, day, day)['skipped_days'] == 1
                src.fetch_entry.side_effect = lambda e: tagged(e, CAPTURE + timedelta(days=2))
                assert fetch_omie(store, day, day, refresh=True)['inserted_versions'] == 192
                assert store.status()[0]['versions'] == 480

    with it('keeps completed days after failure and never commits a partial revision set'):
        day = date(2025, 10, 1)
        other = day + timedelta(days=1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            with patch('guess_omie_price.cli.datetime') as clock, patch('guess_omie_price.cli.OmieSource') as source, patch('guess_omie_price.cli.time.sleep'):
                clock.now.return_value = CAPTURE + timedelta(hours=5)
                src = source.return_value
                src.entries.side_effect = lambda d: [entry(d)] if d == day else [entry(d), entry(d, 2)]
                src.fetch_entry.side_effect = [tagged(entry(day), CAPTURE), tagged(entry(other), CAPTURE), SourceError('unavailable')]
                reject(lambda: fetch_omie(store, day, other))
                assert len(stored_day(store, day, 'ES', CAPTURE)) == 96
                assert stored_day(store, other, 'ES', CAPTURE) == []
                src.fetch_entry.side_effect = lambda e: tagged(e, CAPTURE + timedelta(hours=e.revision))
                assert fetch_omie(store, day, other) == {'downloaded_days': 1, 'skipped_days': 1, 'inserted_versions': 384}

    with it('selects the highest known revision even when an older file was captured later'):
        day = date(2025, 10, 1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(tagged(entry(day, 2), CAPTURE, es=99))
            store.save(tagged(entry(day), CAPTURE + timedelta(hours=1)))
            assert daily_price(stored_day(store, day, 'ES', CAPTURE + timedelta(hours=1)), day, 'ES') == 99
            assert all(r.source_revision == 2 for r in stored_day(store, day, 'ES', CAPTURE))
