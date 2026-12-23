import json
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from math import hypot, isclose, tau, cos, sin
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.cli import main
from guess_omie_price.dataset import seasonality
from guess_omie_price.dataset.daily import build_daily_dataset, feature_catalog
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = date(2025, 12, 26)
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)


# Isolate integration and arithmetic tests from the installed holiday rules.
# The production calendar implementation still computes all flags and duration.
def fake_holidays(country, years):
    common = {date(y, 1, 1) for y in years} | {date(y, 12, 25) for y in years}
    specific = {date(y, 10, 12 if country == 'ES' else 5) for y in years}
    return common | specific


def holiday_fixture():
    return patch.dict('sys.modules', {'holidays': SimpleNamespace(country_holidays=fake_holidays)})


def database(directory):
    store = SQLiteStore(Path(directory) / 'calendar.sqlite3')
    store.initialize()
    return store


def build(store, start=DAY, end=None, **kwargs):
    return build_daily_dataset(store, start, end or start, **{
        'snapshot_at': SNAPSHOT, 'include_calendar': True, **kwargs})


with description('Calendar and cyclical seasonality features'):
    with it('exposes 19 unique columns with shared and national scopes'):
        base = feature_catalog()
        extended = feature_catalog(include_calendar=True)
        assert len(base) == 21 and len(extended) == 40
        assert extended[:21] == base
        assert len({s.name for s in extended}) == 40
        assert len(feature_catalog(include_market=True, include_energy=True,
                                   include_calendar=True)) == 105
        specs = {s.name: s for s in extended[21:]}
        assert specs['calendar_day_duration_hours'].unit == 'h'
        assert specs['calendar_day_of_week'].zone == 'ES-PT'
        assert specs['calendar_es_is_holiday'].zone == 'ES'
        assert specs['calendar_pt_is_holiday'].zone == 'PT'
        assert all(s.delivery_offset == 0 and not s.required and s.source == 'CALENDAR'
                   for s in specs.values())

    with it('keeps national holidays and working days separate'):
        with holiday_fixture():
            v = seasonality.calculate(date(2025, 10, 5))
            assert v['calendar_es_is_holiday'] == 0
            assert v['calendar_pt_is_holiday'] == 1
            assert v['calendar_is_weekend'] == 1
            assert v['calendar_pt_is_working_day'] == v['calendar_es_is_working_day'] == 0
            v = seasonality.calculate(date(2025, 10, 6))
            assert v['calendar_pt_is_after_holiday'] == 1
            assert v['calendar_es_is_after_holiday'] == 0
            assert v['calendar_es_is_working_day'] == 1

    with it('uses the delivery date including holidays next to the year boundary'):
        with holiday_fixture():
            v = seasonality.calculate(date(2025, 12, 31))
            assert v['calendar_day_of_week'] == 2 and v['calendar_month'] == 12
            assert v['calendar_es_is_before_holiday'] == v['calendar_pt_is_before_holiday'] == 1
            v = seasonality.calculate(date(2026, 1, 2))
            assert v['calendar_es_is_after_holiday'] == 1
            v = seasonality.calculate(DAY)
            assert v['calendar_es_is_bridge_day'] == v['calendar_pt_is_bridge_day'] == 1
            assert v['calendar_es_is_working_day'] == 1

    with it('encodes the weekly cycle with Monday at zero and continuous wraparound'):
        monday = date(2025, 12, 22)
        with holiday_fixture():
            values = [seasonality.calculate(monday+timedelta(days=i)) for i in range(8)]
        for i, v in enumerate(values):
            assert isclose(v['calendar_week_sin'], sin(tau*(i % 7)/7), abs_tol=1e-12)
            assert isclose(v['calendar_week_cos'], cos(tau*(i % 7)/7), abs_tol=1e-12)
            assert isclose(hypot(v['calendar_week_sin'], v['calendar_week_cos']), 1)
        assert values[0]['calendar_week_sin'] == values[-1]['calendar_week_sin'] == 0
        assert values[0]['calendar_week_cos'] == values[-1]['calendar_week_cos'] == 1

    with it('normalizes annual phase by the actual leap or common year length'):
        with holiday_fixture():
            for day, offset, length in ((date(2024, 2, 29), 59, 366),
                                        (date(2024, 12, 31), 365, 366),
                                        (date(2025, 12, 31), 364, 365),
                                        (date(2026, 1, 1), 0, 365)):
                v = seasonality.calculate(day)
                assert v['calendar_day_of_year'] == offset+1
                assert isclose(v['calendar_year_sin'], sin(tau*offset/length), abs_tol=1e-12)
                assert isclose(v['calendar_year_cos'], cos(tau*offset/length), abs_tol=1e-12)
                assert isclose(hypot(v['calendar_year_sin'], v['calendar_year_cos']), 1)

    with it('uses the actual market day duration through DST transitions'):
        with holiday_fixture():
            for day, hours in ((date(2025, 3, 29), 24), (date(2025, 3, 30), 23),
                               (date(2025, 10, 26), 25)):
                assert seasonality.calculate(day)['calendar_day_duration_hours'] == hours

    with it('keeps deterministic features independent of strict and reconstructed observation policies'):
        with TemporaryDirectory() as directory, holiday_fixture():
            store = database(directory)
            base = build(store, include_calendar=False).rows[0]
            for policy in ('strict', 'reconstructed'):
                dataset = build(store, policy=policy)
                row = dataset.rows[0]
                assert row.required_missing == base.required_missing
                assert row.optional_missing == base.optional_missing
                assert not row.complete and not row.reconstructed
                assert len(row.features) == 40
                for name, f in row.features.items():
                    if name.startswith('calendar_'):
                        assert f.value is not None and f.quality.complete
                        assert f.quality.expected == f.quality.reconstructed == 0
                        assert not f.selected
                        assert dataset.summary()['missing_by_feature'][name] == 0
                    else:
                        assert f == base.features[name]

    with it('exports calendar metadata and independent optional feature groups through the CLI'):
        with TemporaryDirectory() as directory, holiday_fixture():
            store = database(directory)
            output = StringIO()
            args = ['--db', str(store.path), 'dataset', '--from', str(DAY), '--to', str(DAY),
                    '--market-features', '--energy-features', '--calendar-features',
                    '--snapshot-at', SNAPSHOT.isoformat(), '--include-evidence']
            with patch('guess_omie_price.cli.version', return_value='2.0.0.dev1'), redirect_stdout(output):
                assert main(args) == 0
            payload = json.loads(output.getvalue())
            assert payload['dataset_version'] == '5'
            assert len(payload['feature_catalog']) == len(payload['rows'][0]['features']) == 105
            metadata = payload['calendar_metadata']
            assert metadata['countries'] == ['ES', 'PT']
            assert metadata['timezone'] == 'Europe/Madrid'
            assert metadata['availability'] == 'deterministic_current_rules'
            assert metadata['historical_holiday_availability_verified'] is False
            assert 'holidays_version' in metadata and 'tzdata_version' in metadata
            fingerprint = metadata['timezone_rules']['sha256']
            assert fingerprint is None or len(fingerprint) == 64
            assert payload['rows'][0]['feature_evidence']['calendar_es_is_holiday'] == []
            assert 'calendar_metadata' not in build(store, include_calendar=False).to_dict()

    with it('integrates actual national holiday rules for Spain and Portugal'):
        # Spain's Constitution Day and Portugal's Restoration of Independence.
        for day, es, pt in ((date(2025, 12, 1), 0, 1), (date(2025, 12, 6), 1, 0),
                            (date(2025, 12, 25), 1, 1)):
            v = seasonality.calculate(day)
            assert v['calendar_es_is_holiday'] == es
            assert v['calendar_pt_is_holiday'] == pt
        assert seasonality.metadata()['holidays_version'] is not None
