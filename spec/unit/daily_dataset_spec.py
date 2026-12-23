import json
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.cli import main
from guess_omie_price.dataset.availability import local_at, prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset, feature_catalog
from guess_omie_price.sources import esios, mibgas, omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = date(2025, 10, 26)
CAPTURE = datetime(2026, 12, 22, 16, tzinfo=UTC)


@contextmanager
def database():
    with TemporaryDirectory() as directory:
        store = SQLiteStore(Path(directory) / 'daily.sqlite3')
        store.initialize()
        yield store


def electric(day, *, capture=CAPTURE, known=False, features=True, label=True):
    previous = day-timedelta(days=1)
    cutoff = prediction_cutoff(day)
    observed = cutoff if known else capture
    if features:
        for zone, value in (('ES', -5.), ('PT', 16.)):
            for start, end in omie.delivery_intervals(previous):
                yield Observation(omie.SOURCE, omie.INDICATOR, zone, omie.UNIT,
                                  start, end, value, observed)
        updated = local_at(previous, time(10, 50))
        for indicator, value in zip(esios.INDICATORS.values(), (50., 10., 5., 15.), strict=True):
            for start, end in esios.hourly_intervals(day):
                yield Observation(esios.SOURCE, indicator, esios.ZONE, esios.UNIT,
                                  start, end, value, observed, source_updated_at=updated)
    if label:
        for i, (start, end) in enumerate(omie.delivery_intervals(day)):
            yield Observation(omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
                              start, end, float(i), capture)


def gas(day, indicator, value=20., capture=CAPTURE):
    start, end = mibgas.gas_interval(day)
    return Observation(mibgas.SOURCE, indicator, mibgas.ZONE, mibgas.UNIT,
                       start, end, value, capture)


def build(store, day=DAY, **kwargs):
    return build_daily_dataset(store, day, day, **{'snapshot_at': CAPTURE, 'policy': 'reconstructed', **kwargs})


def rejects(fn):
    try:
        fn()
    except ValueError:
        pass
    else:
        raise AssertionError('Expected validation error')


with description('Daily point-in-time dataset'):
    with it('aligns the previous electricity day and target forecasts while aggregating complete intervals'):
        for day, target_periods, hours, lag_periods in (
            (date(2025, 3, 30), 23, 23, 24),
            (date(2025, 10, 1), 96, 24, 24),
            (DAY, 100, 25, 96),
            (DAY+timedelta(days=1), 96, 24, 100),
        ):
            with database() as store:
                store.save(electric(day))
                result = build(store, day)
                row = result.rows[0]
                assert row.complete and row.reconstructed
                assert len(result.catalog) == 21
                assert row.features['omie_es_lag1'].value == -5.
                assert row.features['omie_es_lag1'].quality.expected == lag_periods
                assert row.features['omie_pt_lag1'].value == 16.
                assert row.features['demand_forecast_d1'].value == hours*50.
                assert row.features['wind_pv_forecast_d1'].value == hours*15.
                assert row.target.quality.expected == target_periods
                assert row.target.value == (target_periods-1)/2
                assert len(row.optional_missing) == 15

    with it('keeps strict and reconstructed samples distinct, without dropping incomplete days'):
        with database() as store:
            store.save(electric(DAY))
            strict = build(store, policy='strict')
            row = strict.rows[0]
            assert len(strict.rows) == 1 and not row.complete and not row.reconstructed
            assert len(row.required_missing) == 6 and row.target.value == 49.5
            assert strict.summary()['required_feature_missing_days'] == 1
            assert build(store).summary()['complete_reconstructed_days'] == 1
        with database() as store:
            store.save(electric(DAY, known=True))
            strict = build(store, policy='strict')
            assert strict.rows[0].complete and not strict.rows[0].reconstructed
            assert strict.summary()['complete_reconstructed_days'] == 0

    with it('aligns all gas session features and leaves unsupported reconstructions missing'):
        with database() as store:
            previous = DAY-timedelta(days=1)
            store.save(electric(DAY))
            store.save([gas(previous, 'pvb_api_day_ahead', 0.),
                        gas(DAY, 'pvb_api_day_ahead', 99.),
                        gas(DAY, 'pvb_d1_auction_price', 10.),
                        gas(DAY, 'pvb_d1_reference_price', 99.),
                        gas(previous, 'pvb_d1_reference_price', 11.),
                        gas(previous, 'pvb_d1_last_price', 12.),
                        gas(DAY, 'pvb_d2_auction_price', 20.),
                        gas(DAY, 'pvb_d2_last_price', 21.),
                        gas(DAY, 'pvb_d3_reference_price', 30.),
                        gas(previous, 'mibgas_es_index', 99.)])
            row = build(store).rows[0]
            values = {name: f.value for name, f in row.features.items()}
            assert values['pvb_api_day_ahead_lag1'] == 0.
            assert values['pvb_d1_auction_price'] == 10.
            assert values['pvb_d1_reference_price_lag1'] == 11.
            assert values['pvb_d1_last_price_lag1'] == 12.
            assert values['pvb_d2_auction_price'] == 20.
            assert values['pvb_d2_last_price'] == 21.
            assert values['pvb_d3_reference_price'] == 30.
            assert values['mibgas_es_index_lag1'] is None
            assert row.complete and len(row.optional_missing) == 8

    with it('never aggregates a partial required series or borrows other days'):
        with database() as store:
            rows = list(electric(DAY))
            incomplete = next(r for r in rows if r.indicator == 'demand_forecast_d1')
            store.save(r for r in rows if r != incomplete)
            alternate = replace(incomplete, delivery_start=incomplete.delivery_start-timedelta(days=2),
                                delivery_end=incomplete.delivery_end-timedelta(days=2))
            store.save([alternate])
            row = build(store).rows[0]
            f = row.features['demand_forecast_d1']
            assert f.value is None and f.quality.missing == 1
            assert row.required_missing == ('demand_forecast_d1',)
            assert not row.complete

    with it('invalidates negative energy or unexpected intervals instead of aggregating them'):
        with database() as store:
            rows = list(electric(DAY))
            idx = next(i for i, r in enumerate(rows) if r.indicator == 'wind_forecast_d1')
            rows[idx] = replace(rows[idx], value=-1.)
            malformed = replace(rows[idx], indicator='pv_forecast_d1', value=10.,
                                delivery_end=rows[idx].delivery_start+timedelta(minutes=30))
            store.save([*rows, malformed])
            row = build(store).rows[0]
            assert row.required_missing == ('wind_forecast_d1', 'pv_forecast_d1')
            wind = row.features['wind_forecast_d1']
            pv = row.features['pv_forecast_d1']
            assert wind.quality.unexpected == wind.quality.missing == 1
            assert pv.quality.unexpected == 1 and pv.quality.missing == 0
            assert wind.value is None and pv.value is None

    with it('keeps target versions separate even when their publication is before the cutoff'):
        with database() as store:
            rows = list(electric(DAY))
            store.save(rows)
            before = build(store).rows[0]
            labels = list(electric(DAY, features=False))
            revised = [replace(r, value=90., published_at=prediction_cutoff(DAY)) for r in labels]
            # Earlier explicit publication is not the latest availability, so
            # start from an isolated store to test a hypothetical early label.
        with database() as store:
            store.save([r for r in rows if r not in labels] + revised)
            after = build(store).rows[0]
            assert after.target.value == 90.
            assert before.features == after.features
            assert not any(s.observation.delivery_start >= omie.delivery_intervals(DAY)[0][0]
                           for name, f in after.features.items() if name.startswith('omie_')
                           for s in f.selected)

    with it('selects only captured retrospective labels within the fixed snapshot'):
        with database() as store:
            original = list(electric(DAY, features=False))
            new = [replace(r, retrieved_at=CAPTURE+timedelta(days=1), value=75.) for r in original]
            store.save([*original, *new])
            assert build(store).rows[0].target.value == 49.5
            later = build(store, snapshot_at=CAPTURE+timedelta(days=1)).rows[0]
            assert later.target.value == 75. and later.target.observations == tuple(new)
            no_capture = build(store, snapshot_at=CAPTURE-timedelta(seconds=1)).rows[0]
            assert no_capture.target.value is None and no_capture.target.quality.missing == 100

    with it('rejects incomplete or unexpected target periods independently of the inputs'):
        with database() as store:
            rows = list(electric(DAY))
            label = list(electric(DAY, features=False))[0]
            store.save(r for r in rows if r != label)
            row = build(store).rows[0]
            assert not row.required_missing and not row.complete and row.target.value is None
            assert row.target.quality.missing == 1
            store.save([label, replace(label, delivery_end=label.delivery_start+timedelta(minutes=5))])
            row = build(store).rows[0]
            assert row.target.value is None and row.target.quality.unexpected == 1

    with it('produces chronological inclusive rows with a stable schema for an empty database'):
        with database() as store:
            result = build_daily_dataset(store, DAY, DAY+timedelta(days=1),
                                         snapshot_at=CAPTURE)
            assert [r.day for r in result.rows] == [DAY, DAY+timedelta(days=1)]
            assert result.summary()['complete_days'] == 0
            assert result.summary()['target_missing_days'] == 2
            assert all(v == 2 for v in result.summary()['missing_by_feature'].values())
            assert list(result.rows[0].features) == [s.name for s in feature_catalog()]

    with it('exports configuration, values and optional exact-version evidence as JSON'):
        with database() as store:
            store.save(electric(DAY))
            result = build(store)
            payload = json.loads(json.dumps(result.to_dict(include_evidence=True)))
            row = payload['rows'][0]
            assert payload['snapshot_at'] == CAPTURE.isoformat()
            assert payload['policy'] == 'reconstructed' and payload['policy_version'] == '1'
            assert 'target_eur_mwh' not in row['features'] and row['target_eur_mwh'] == 49.5
            evidence = row['feature_evidence']['demand_forecast_d1'][0]
            assert evidence['observation']['retrieved_at'] == CAPTURE.isoformat()
            assert evidence['availability']['rule'] == 'esios-d1-schedule-and-update'
            assert evidence['availability']['effective_at'] <= row['cutoff']
            assert len(row['target_evidence']) == 100
            assert 'feature_evidence' not in result.to_dict()['rows'][0]
            assert 'rows' not in result.to_dict(summary_only=True)

    with it('rejects invalid date ranges, policies, clocks or snapshots'):
        with database() as store:
            rejects(lambda: build_daily_dataset(store, DAY, DAY-timedelta(days=1),
                                                snapshot_at=CAPTURE))
            rejects(lambda: build(store, policy='unknown'))
            rejects(lambda: build(store, clock=time(12, 40)))
            rejects(lambda: build(store, snapshot_at=CAPTURE.replace(tzinfo=None)))
            rejects(lambda: build(store, snapshot_at=prediction_cutoff(DAY)-timedelta(seconds=1)))

    with it('exposes the daily dataset and fixed snapshot through the CLI'):
        with database() as store:
            store.save(electric(DAY))
            output = StringIO()
            args = ['--db', str(store.path), 'dataset', '--from', str(DAY), '--to', str(DAY),
                    '--policy', 'reconstructed', '--snapshot-at', CAPTURE.isoformat(), '--summary-only']
            with patch('guess_omie_price.cli.version', return_value='2.0.0.dev1'), redirect_stdout(output):
                assert main(args) == 0
            report = json.loads(output.getvalue())
            assert report['summary']['complete_days'] == 1 and 'rows' not in report
            assert report['snapshot_at'] == CAPTURE.isoformat()
