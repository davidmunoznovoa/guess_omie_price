import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from mamba import description, it

from guess_omie_price.cli import fetch_esios
from guess_omie_price.sources import esios
from guess_omie_price.sources.http import SourceError
from guess_omie_price.storage.sqlite import SQLiteStore, SCHEMA

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'esios'
CAPTURE = datetime(2026, 12, 22, 15, tzinfo=UTC)
CASES = [('20230115', 24), ('20250329', 24), ('20250330', 23),
         ('20251001', 24), ('20251026', 25), ('20260329', 23)]


def fixture(indicator, key):
    return json.loads((FIXTURES / f'{indicator}_{key}.json').read_text(encoding='utf-8'))


def synthetic(indicator, day):
    return {'indicator': {'id': indicator, 'magnitud': [{'id': 13}], 'tiempo': [{'id': 4}],
                          'geos': [{'geo_id': 8741}],
                          'values_updated_at': (esios.hourly_intervals(day)[0][0] - timedelta(hours=13)).isoformat(),
                          'values': [{'geo_id': 8741, 'value': 100.0,
                                      'datetime': start.astimezone(esios.TZ).isoformat(),
                                      'datetime_utc': start.isoformat()}
                                     for start, end in esios.hourly_intervals(day)]}}


def reject(fn):
    try:
        fn()
    except (SourceError, ValueError):
        return
    raise AssertionError('Expected validation error')


def rows_for(day):
    return [row for indicator in esios.INDICATORS
            for row in esios.parse_forecast(synthetic(indicator, day), indicator, day, CAPTURE)]


with description('ESIOS D+1 forecasts'):
    with it('parses all 24 fixtures with exact hourly UTC coverage and metadata'):
        for key, n in CASES:
            day = datetime.strptime(key, '%Y%m%d').date()
            for indicator in esios.INDICATORS:
                payload = fixture(indicator, key)
                rows = esios.parse_forecast(payload, indicator, day, CAPTURE)
                assert len(rows) == n
                assert esios.complete_day(rows, day, esios.INDICATORS[indicator])
                assert all(r.published_at is None and r.available_at == CAPTURE for r in rows)
                assert all(r.source_updated_at == datetime.fromisoformat(payload['indicator']['values_updated_at']) for r in rows)
                assert rows[0].source_updated_at.astimezone(esios.TZ).date() == day - timedelta(days=1)

    with it('preserves reported first and last values and zero PV at night'):
        day = date(2025, 10, 1)
        for indicator, first, last in [(1775, 23257.0, 25025.5), (1777, 4756.8, 5138.3),
                                       (1779, 0.0, 0.0), (10358, 4756.8, 5138.3)]:
            rows = esios.parse_forecast(fixture(indicator, '20251001'), indicator, day, CAPTURE)
            assert rows[0].value == first and rows[-1].value == last

    with it('preserves repeated hours and skips nonexistent local hours'):
        for key, n in [('20251026', 2), ('20250330', 0), ('20260329', 0)]:
            day = datetime.strptime(key, '%Y%m%d').date()
            rows = esios.parse_forecast(fixture(1775, key), 1775, day, CAPTURE)
            hours = [r.delivery_start.astimezone(esios.TZ) for r in rows if r.delivery_start.astimezone(esios.TZ).hour == 2]
            assert len(hours) == n
            if n:
                assert {h.fold for h in hours} == {0, 1}

    with it('rejects wrong indicator, magnitude, resolution or missing geography'):
        day = date(2025, 3, 29)
        for key, val in [('id', 1777), ('magnitud', [{'id': 1}]), ('tiempo', [{'id': 1}]), ('geos', [])]:
            payload = synthetic(1775, day)
            payload['indicator'][key] = val
            reject(lambda: esios.parse_forecast(payload, 1775, day, CAPTURE))

    with it('rejects missing, duplicate and inconsistent timestamps'):
        day = date(2025, 3, 29)
        for mode in ('missing', 'duplicate', 'mismatch', 'naive'):
            payload = synthetic(1775, day)
            rows = payload['indicator']['values']
            if mode == 'missing':
                rows.pop()
            elif mode == 'duplicate':
                rows.append(rows[0])
            elif mode == 'mismatch':
                rows[0]['datetime'] = rows[1]['datetime']
            else:
                rows[0]['datetime_utc'] = '2025-03-28T23:00:00'
            reject(lambda: esios.parse_forecast(payload, 1775, day, CAPTURE))

    with it('rejects invalid energy and accepts absent update metadata'):
        day = date(2025, 3, 29)
        for value in (None, float('nan'), -1, True, '100'):
            payload = synthetic(1775, day)
            payload['indicator']['values'][0]['value'] = value
            reject(lambda: esios.parse_forecast(payload, 1775, day, CAPTURE))
        payload = synthetic(1775, day)
        del payload['indicator']['values_updated_at']
        assert esios.parse_forecast(payload, 1775, day, CAPTURE)[0].source_updated_at is None

    with it('uses the token header and exact local date bounds without redirects'):
        day = date(2025, 3, 30)
        client = Mock()
        client.get.return_value = Mock(status_code=200)
        client.get.return_value.json.side_effect = [synthetic(i, day) for i in esios.INDICATORS]
        with patch('guess_omie_price.sources.esios.clock.sleep') as sleep:
            assert len(esios.EsiosSource(client, 'fake-token').fetch_day(day)) == 92
            assert sleep.call_count == 3
        first = client.get.call_args_list[0]
        assert first.args == (esios.URL + '/1775',)
        assert first.kwargs['headers']['x-api-key'] == 'fake-token'
        assert first.kwargs['params'] == {'start_date': '2025-03-30T00:00:00+01:00', 'end_date': '2025-03-30T23:59:59+02:00'}
        assert first.kwargs['allow_redirects'] is False
        reject(lambda: esios.EsiosSource(client, ''))

    with it('rejects invalid JSON and unexpected redirects'):
        client = Mock()
        day = date(2025, 3, 29)
        client.get.return_value = Mock(status_code=302)
        reject(lambda: esios.EsiosSource(client, 'fake').fetch_indicator(1775, day))
        client.get.return_value.status_code = 200
        client.get.return_value.json.side_effect = ValueError('bad json')
        reject(lambda: esios.EsiosSource(client, 'fake').fetch_indicator(1775, day))

    with it('migrates schema 1 with existing prices and keeps update metadata separate'):
        day = date(2025, 3, 29)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            with store.connect() as db:
                db.executescript(SCHEMA + '\nPRAGMA user_version=1;')
                db.execute('INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                           ('OMIE', 'day_ahead_price', 'ES', 'EUR/MWh', '2025-03-28T23:00:00.000000+00:00',
                            '2025-03-29T00:00:00.000000+00:00', 42.0, CAPTURE.isoformat(timespec='microseconds'), None,
                            CAPTURE.isoformat(timespec='microseconds')))
            store.initialize()
            store.initialize()
            assert store.as_of('OMIE', 'day_ahead_price', 'ES', CAPTURE)[0].value == 42
            rows = rows_for(day)
            assert store.save(rows) == 96
            assert store.save(rows) == 0
            assert esios.stored_day(store, day, 'demand_forecast_d1', CAPTURE - timedelta(seconds=1)) == []
            assert esios.stored_day(store, day, 'demand_forecast_d1', CAPTURE) == rows[:24]

    with it('skips complete days, refreshes explicitly and resumes after failure'):
        day = date(2025, 3, 29)
        other = day + timedelta(days=1)
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            with patch('guess_omie_price.cli.datetime') as clock, patch('guess_omie_price.cli.esios.EsiosSource') as source:
                clock.now.return_value = CAPTURE
                source.return_value.fetch_day.side_effect = [rows_for(day), SourceError('failed')]
                reject(lambda: fetch_esios(store, day, other))
                assert len(esios.stored_day(store, day, 'demand_forecast_d1', CAPTURE)) == 24
                assert esios.stored_day(store, other, 'demand_forecast_d1', CAPTURE) == []
                source.return_value.fetch_day.side_effect = None
                source.return_value.fetch_day.return_value = rows_for(other)
                assert fetch_esios(store, day, other) == {'downloaded_days': 1, 'skipped_days': 1, 'inserted_versions': 92}
                clock.now.return_value = CAPTURE + timedelta(hours=1)
                source.return_value.fetch_day.return_value = [replace(row, retrieved_at=CAPTURE + timedelta(hours=1))
                                                             for row in rows_for(day)]
                assert fetch_esios(store, day, day, refresh=True) == {'downloaded_days': 1, 'skipped_days': 0, 'inserted_versions': 96}
