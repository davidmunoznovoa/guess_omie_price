import json
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from statistics import mean, pstdev
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.cli import main
from guess_omie_price.dataset import energy
from guess_omie_price.dataset.availability import local_at, prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.sources import esios, mibgas
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = date(2025, 10, 26)
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)


def database(directory):
    store = SQLiteStore(Path(directory) / 'energy.sqlite3')
    store.initialize()
    return store


def forecast(day, indicator, value, *, capture=SNAPSHOT, updated=None):
    updated = updated or local_at(day-timedelta(days=1), time(10, 50))
    return [Observation(esios.SOURCE, indicator, esios.ZONE, esios.UNIT,
                        start, end, value(i) if callable(value) else value, capture,
                        source_updated_at=updated)
            for i, (start, end) in enumerate(esios.hourly_intervals(day))]


def gas(day, indicator, value, *, capture=SNAPSHOT, published=None):
    start, end = mibgas.gas_interval(day)
    return Observation(mibgas.SOURCE, indicator, mibgas.ZONE, mibgas.UNIT,
                       start, end, value, capture, published_at=published)


def build(store, day=DAY, **kwargs):
    return build_daily_dataset(store, day, day, **{
        'snapshot_at': SNAPSHOT, 'policy': 'reconstructed', 'include_energy': True, **kwargs})


with description('Energy fundamentals feature engineering'):
    with it('computes normalized power, residual energy and shares on 23, 24 and 25 hour days'):
        for day in (date(2025, 3, 30), date(2025, 10, 1), DAY):
            with TemporaryDirectory() as directory:
                store = database(directory)
                for indicator, value in ((energy.DEMAND, 50.), (energy.WIND, 10.),
                                         (energy.PV, 5.), (energy.RENEWABLE, 15.)):
                    store.save(forecast(day, indicator, value))
                row = build(store, day).rows[0]
                f = lambda n: row.features[n].value
                hours = len(esios.hourly_intervals(day))
                assert f('esios_demand_mean_mw') == 50
                assert f('esios_wind_mean_mw') == 10
                assert f('esios_pv_mean_mw') == 5
                assert f('esios_wind_pv_mean_mw') == 15
                assert f('esios_residual_energy_mwh') == hours*35
                assert f('esios_residual_mean_mw') == 35
                assert f('esios_wind_share') == .2
                assert f('esios_pv_share') == .1
                assert f('esios_wind_pv_share') == .3
                q = row.features['esios_residual_mean_mw'].quality
                assert q.expected == q.present == q.reconstructed == 2*hours

    with it('calculates residual profile and UTC ramps including repeated local hours'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            demand = forecast(DAY, energy.DEMAND, lambda i: 40 + i)
            renewable = forecast(DAY, energy.RENEWABLE, lambda i: 60 if i == 3 else 10)
            store.save([*demand, *renewable])
            f = build(store).rows[0].features
            residual = [a.value-b.value for a, b in zip(demand, renewable, strict=True)]
            v = lambda name: f[name].value
            assert v('esios_demand_min') == 40 and v('esios_demand_max') == 64
            assert v('esios_demand_std') == pstdev([r.value for r in demand])
            assert v('esios_demand_ramp_up') == 1 and v('esios_demand_ramp_down') == 0
            assert v('esios_residual_min') == -17 and v('esios_residual_max') == 54
            assert v('esios_residual_std') == pstdev(residual)
            assert v('esios_residual_ramp_up') == 51 and v('esios_residual_ramp_down') == 49
            assert v('esios_residual_evening_minus_midday_mw') == 6
            assert f['esios_residual_mean_mw'].selected[:25] == f[energy.DEMAND].selected

    with it('keeps negative residuals and does not divide by zero or substitute a different series'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            store.save(forecast(DAY, energy.DEMAND, 0))
            store.save(forecast(DAY, energy.RENEWABLE, 10))
            f = build(store).rows[0].features
            assert f['esios_residual_mean_mw'].value == -10
            share = f['esios_wind_pv_share']
            assert share.value is None and share.quality.complete
            assert f['esios_wind_share'].value is None
            assert f['esios_wind_share'].quality.missing == 25

    with it('requires complete inputs and excludes negative forecast observations'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            store.save(forecast(DAY, energy.DEMAND, 50)[:-1])
            rows = forecast(DAY, energy.RENEWABLE, 15)
            store.save([replace(rows[0], value=-1), *rows[1:]])
            f = build(store).rows[0].features
            q = f['esios_residual_mean_mw'].quality
            assert q.expected == 50 and q.missing == 2 and q.unexpected == 1
            assert f['esios_residual_energy_mwh'].value is None
            assert f['esios_residual_ramp_up'].value is None

    with it('uses the same eligible forecast revisions as the base columns'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            cutoff = prediction_cutoff(DAY)
            original = forecast(DAY, energy.DEMAND, 50, capture=cutoff)
            late = forecast(DAY, energy.DEMAND, 100, updated=cutoff+timedelta(minutes=1))
            store.save([*original, *late, *forecast(DAY, energy.RENEWABLE, 15, capture=cutoff)])
            for policy in ('strict', 'reconstructed'):
                f = build(store, policy=policy).rows[0].features
                assert f['esios_residual_mean_mw'].value == 35
                assert f['esios_residual_mean_mw'].quality.reconstructed == 0
                assert all(s.availability.effective_at <= cutoff for s in f['esios_residual_mean_mw'].selected)

    with it('computes gas auction lags and rolling windows from consecutive delivery dates'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            for lag in range(8):
                store.save([gas(DAY-timedelta(days=lag), energy.AUCTION, 20-lag)])
            f = build(store).rows[0].features
            v = lambda suffix: f[f'{energy.AUCTION}_{suffix}'].value
            assert v('lag1') == 19 and v('lag7') == 13
            assert v('change_1d') == 1
            for days in (3, 7):
                values = [20-lag for lag in range(days)]
                assert v(f'rolling_mean_{days}d') == mean(values)
                assert v(f'rolling_std_{days}d') == pstdev(values)
            assert f[f'{energy.AUCTION}_rolling_mean_7d'].quality.expected == 7
            assert len(f[f'{energy.AUCTION}_rolling_mean_7d'].selected) == 7
            assert build(store, policy='strict').rows[0].features[f'{energy.AUCTION}_lag1'].value is None

    with it('does not shift gas windows across missing days or use explicitly late versions'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            cutoff = prediction_cutoff(DAY)
            previous = DAY-timedelta(days=1)
            store.save([gas(DAY, energy.AUCTION, 0, capture=cutoff),
                        gas(previous, energy.AUCTION, 4, capture=cutoff),
                        gas(previous, energy.AUCTION, 99, published=cutoff+timedelta(seconds=1)),
                        gas(DAY-timedelta(days=3), energy.AUCTION, 7)])
            f = build(store).rows[0].features
            assert f[f'{energy.AUCTION}_change_1d'].value == -4
            assert f[f'{energy.AUCTION}_lag1'].value == 4
            assert f[f'{energy.AUCTION}_rolling_mean_3d'].value is None
            assert f[f'{energy.AUCTION}_rolling_mean_3d'].quality.missing == 1

    with it('compares gas sessions for the same delivery and distinguishes previous-day index'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            previous = DAY-timedelta(days=1)
            store.save([gas(DAY, energy.AUCTION, 30),
                        gas(DAY, 'pvb_d2_auction_price', 28),
                        gas(DAY, 'pvb_d3_auction_price', 27),
                        gas(DAY, 'pvb_d2_reference_price', 29),
                        gas(DAY, 'pvb_d3_reference_price', 26),
                        gas(previous, 'pvb_api_day_ahead', 25),
                        gas(DAY, 'pvb_api_day_ahead', 100),
                        gas(previous, 'pvb_d2_reference_price', 80),
                        gas(DAY, 'pvb_d1_reference_price', 99)])
            f = build(store).rows[0].features
            assert f['pvb_d1_auction_minus_d2_auction'].value == 2
            assert f['pvb_d1_auction_minus_d3_auction'].value == 3
            assert f['pvb_d1_auction_minus_d2_reference'].value == 1
            assert f['pvb_d1_auction_minus_d3_reference'].value == 4
            assert f['pvb_d2_reference_minus_d3_reference'].value == 3
            diff = f['pvb_d1_auction_minus_api_lag1']
            assert diff.value == 5
            assert diff.selected[1].observation.delivery_start == mibgas.gas_interval(previous)[0]

    with it('keeps both feature groups optional and exposes named dependencies through the CLI'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            store.save([*forecast(DAY, energy.DEMAND, 50), *forecast(DAY, energy.RENEWABLE, 15)])
            base = build(store, include_energy=False).rows[0]
            expanded = build(store, include_market=True).rows[0]
            assert len(expanded.features) == 86 and len(energy.METRICS) == 33
            assert len(build(store).catalog) == 54
            assert expanded.required_missing == base.required_missing
            assert all(expanded.features[k] == f for k, f in base.features.items())
            output = StringIO()
            args = ['--db', str(store.path), 'dataset', '--from', str(DAY), '--to', str(DAY),
                    '--energy-features', '--market-features', '--policy', 'reconstructed',
                    '--include-evidence', '--snapshot-at', SNAPSHOT.isoformat()]
            with patch('guess_omie_price.cli.version', return_value='2.0.0.dev1'), redirect_stdout(output):
                assert main(args) == 0
            payload = json.loads(output.getvalue())
            assert payload['dataset_version'] == '5'
            specs = {s['name']: s for s in payload['feature_catalog']}
            assert specs['esios_residual_ramp_up']['output_unit'] == 'MW/h'
            assert specs['esios_residual_ramp_up']['dependencies'] == [
                {'indicator': energy.DEMAND, 'delivery_offset': 0},
                {'indicator': energy.RENEWABLE, 'delivery_offset': 0}]
            assert len(payload['rows'][0]['feature_evidence']['esios_residual_ramp_up']) == 50
            assert payload['summary']['missing_by_feature']['pvb_d1_auction_price_lag7'] == 1

    with it('caches gas candidates across overlapping windows but applies each current cutoff'):
        with TemporaryDirectory() as directory:
            store = database(directory)
            prev = DAY-timedelta(days=1)
            cutoff = prediction_cutoff(DAY)
            store.save([gas(prev, energy.AUCTION, 20, capture=cutoff),
                        gas(prev, energy.AUCTION, 40, capture=cutoff+timedelta(hours=1)),
                        gas(DAY-timedelta(days=2), energy.AUCTION, 10, capture=cutoff),
                        gas(DAY, energy.AUCTION, 30, capture=cutoff),
                        gas(DAY+timedelta(days=1), energy.AUCTION, 50,
                            capture=prediction_cutoff(DAY+timedelta(days=1)))])
            with patch.object(store, 'versions', wraps=store.versions) as spy:
                result = build_daily_dataset(store, DAY, DAY+timedelta(days=1),
                                             snapshot_at=SNAPSHOT, include_energy=True)
            assert result.rows[0].features[f'{energy.AUCTION}_lag1'].value == 20
            # The same delivery D-1 enters both windows with different versions.
            assert result.rows[0].features[f'{energy.AUCTION}_rolling_mean_3d'].value == 20
            assert result.rows[1].features[f'{energy.AUCTION}_lag1'].value == 30
            assert result.rows[1].features[f'{energy.AUCTION}_rolling_mean_3d'].value == 40
            calls = [c for c in spy.call_args_list if c.args[:2] == (mibgas.SOURCE, energy.AUCTION)]
            assert len(calls) == 9
