import json
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from statistics import pstdev
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.cli import main
from guess_omie_price.dataset.availability import prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.dataset.market import METRICS
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = date(2025, 10, 3)
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)


def prices(day, zone, value, *, capture=SNAPSHOT):
    return [Observation(omie.SOURCE, omie.INDICATOR, zone, omie.UNIT,
                        start, end, value(i) if callable(value) else value, capture)
            for i, (start, end) in enumerate(omie.delivery_intervals(day))]


def build(store, day=DAY, **kwargs):
    return build_daily_dataset(store, day, day, **{
        'snapshot_at': SNAPSHOT, 'policy': 'reconstructed', 'include_market': True, **kwargs})


def database(directory):
    store = SQLiteStore(Path(directory) / 'market.sqlite3')
    store.initialize()
    return store


with description('Electricity market feature engineering'):
    with it('computes both zones, exact lags, rolling statistics and changes from calendar days'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            for lag in range(1, 15):
                for zone, factor in [('ES', 1), ('PT', 2)]:
                    store.save(prices(DAY - timedelta(days=lag), zone, lag * factor))
            result = build(store)
            row = result.rows[0]
            assert len(result.catalog) == 21 + 2 * len(METRICS) == 53
            assert len(set(row.features)) == 53
            for zone, factor in [('es', 1), ('pt', 2)]:
                f = lambda suffix: row.features[f'omie_{zone}_{suffix}'].value
                assert f('lag1') == factor and f('lag2') == 2 * factor
                assert f('lag7') == 7 * factor
                for days in (3, 7, 14):
                    assert f(f'rolling_mean_{days}d') == (days + 1) / 2 * factor
                    assert f(f'rolling_std_{days}d') == pstdev([i * factor for i in range(1, days + 1)])
                assert f('change_1d') == -factor and f('change_7d') == -7 * factor
            # D-1 and D-2 have 96 periods, D-3 has 24; equal day weights.
            q = row.features['omie_es_rolling_mean_3d'].quality
            assert q.expected == q.present == q.reconstructed == 216

    with it('computes intraday statistics on real 23, 25, 92 and 100 period curves'):
        for delivery in (date(2025, 3, 30), date(2024, 10, 27),
                         date(2026, 3, 29), date(2025, 10, 26)):
            with TemporaryDirectory() as directory:
                store = database(directory)
                rows = prices(delivery, 'ES', lambda i: (-5, 0, 10)[i % 3])
                store.save(rows)
                f = build(store, delivery + timedelta(days=1)).rows[0].features
                values = [r.value for r in rows]
                assert f['omie_es_lag1_min'].value == -5
                assert f['omie_es_lag1_max'].value == 10
                assert f['omie_es_lag1_range'].value == 15
                assert f['omie_es_lag1_std'].value == pstdev(values)
                assert f['omie_es_lag1_negative_share'].value == values.count(-5) / len(values)
                assert f['omie_es_lag1_zero_share'].value == values.count(0) / len(values)
                assert f['omie_es_lag1_std'].quality.expected == len(values)

    with it('preserves calendar gaps and never substitutes a partial or older day'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            for lag in (1, 3, 7):
                store.save(prices(DAY - timedelta(days=lag), 'ES', lag))
            store.save(prices(DAY - timedelta(days=2), 'ES', 2)[:-1])
            f = build(store).rows[0].features
            assert f['omie_es_lag2'].value is None
            assert f['omie_es_lag2'].quality.missing == 1
            assert f['omie_es_lag7'].value == 7
            assert f['omie_es_rolling_mean_3d'].value is None
            assert f['omie_es_rolling_mean_3d'].quality.missing == 1
            assert f['omie_es_change_1d'].value is None
            assert f['omie_es_change_7d'].value is None

    with it('selects historical curves at each current cutoff rather than using retrospective labels'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            delivery = DAY - timedelta(days=2)
            old = prices(delivery, 'ES', 10, capture=prediction_cutoff(DAY)-timedelta(days=1))
            new = [replace(r, value=50, retrieved_at=prediction_cutoff(DAY)+timedelta(hours=1)) for r in old]
            store.save(old + new)
            store.save(prices(DAY, 'ES', 999, capture=prediction_cutoff(DAY)))
            result = build_daily_dataset(store, DAY, DAY+timedelta(days=1), snapshot_at=SNAPSHOT,
                                         policy='strict', include_market=True)
            first, second = result.rows
            assert first.features['omie_es_lag2'].value == 10
            # D-2 becomes D-3, and the known revision is now allowed.
            assert first.target.value == 999
            assert all(s.observation.delivery_start < omie.delivery_intervals(DAY)[0][0]
                       for name, f in first.features.items() if name.startswith('omie_') for s in f.selected)
            assert any(s.observation.value == 50 for s in second.features['omie_es_rolling_mean_3d'].selected)
            assert all(s.availability.effective_at <= row.cutoff for row in result.rows
                       for f in row.features.values() for s in f.selected)

    with it('excludes a late catalog revision at the cutoff and a later capture at the snapshot'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            delivery = DAY-timedelta(days=1)
            def version(number, modified, value, capture):
                return [replace(r, source_revision=number,
                                source_filename=f'marginalpdbc_{delivery:%Y%m%d}.{number}',
                                source_catalog_modified_at=modified)
                        for r in prices(delivery, 'ES', value, capture=capture)]
            store.save(version(1, '2025-10-01T13:00:00', 10, SNAPSHOT-timedelta(days=2)))
            store.save(version(2, '2025-10-02T15:00:00', 100, SNAPSHOT-timedelta(days=1)))
            store.save(version(3, '2025-10-01T16:00:00', 300, SNAPSHOT+timedelta(days=1)))
            f = build(store).rows[0].features
            assert f['omie_es_lag1_max'].value == 10
            assert {s.observation.source_revision for s in f['omie_es_lag1_max'].selected} == {1}
            assert build(store, policy='strict').rows[0].features['omie_es_lag1_max'].value is None

    with it('keeps new columns optional and preserves original inputs, target and completeness'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            store.save(prices(DAY-timedelta(days=1), 'ES', 0))
            base = build(store, include_market=False).rows[0]
            enhanced = build(store).rows[0]
            assert base.target == enhanced.target and base.complete == enhanced.complete
            assert base.required_missing == enhanced.required_missing
            assert all(enhanced.features[k] == v for k, v in base.features.items())
            assert enhanced.features['omie_es_lag1_zero_share'].value == 1
            assert enhanced.features['omie_es_lag1_negative_share'].value == 0
            assert enhanced.features['omie_es_lag7'].value is None
            assert 'omie_es_lag7' in enhanced.optional_missing

    with it('exports explicit offsets, output units and interval evidence through the CLI'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            store.save(prices(DAY-timedelta(days=1), 'ES', -1))
            output = StringIO()
            args = ['--db', str(store.path), 'dataset', '--from', str(DAY), '--to', str(DAY),
                    '--market-features', '--policy', 'reconstructed', '--include-evidence',
                    '--snapshot-at', SNAPSHOT.isoformat()]
            with patch('guess_omie_price.cli.version', return_value='2.0.0.dev1'), redirect_stdout(output):
                assert main(args) == 0
            payload = json.loads(output.getvalue())
            assert payload['dataset_version'] == '3'
            specs = {s['name']: s for s in payload['feature_catalog']}
            assert specs['omie_es_lag1_negative_share']['output_unit'] == '1'
            assert specs['omie_es_rolling_mean_3d']['delivery_offsets'] == [-3, -2, -1]
            assert specs['omie_es_change_7d']['delivery_offsets'] == [-8, -1]
            row = payload['rows'][0]
            assert row['features']['omie_es_lag1_negative_share'] == 1
            assert len(row['feature_evidence']['omie_es_lag1_negative_share']) == 96
            assert payload['summary']['missing_by_feature']['omie_es_lag7'] == 1

    with it('reuses raw candidate queries but reevaluates eligibility at the next cutoff'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            with patch.object(store, 'versions', wraps=store.versions) as spy:
                build_daily_dataset(store, DAY, DAY+timedelta(days=1), snapshot_at=SNAPSHOT,
                                    include_market=True)
            # OMIE inputs have 15 distinct delivery days for each zone; no
            # repeated disk query for overlapping windows. Exclude ES targets.
            calls = [c for c in spy.call_args_list if c.args[:3] == ('OMIE', 'day_ahead_price', 'PT')]
            assert len(calls) == 15
