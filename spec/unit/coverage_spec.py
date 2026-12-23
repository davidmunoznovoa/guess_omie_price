from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json

from mamba import description, it

from guess_omie_price.cli import main
from guess_omie_price.dataset.coverage import coverage_report, series_catalog
from guess_omie_price.sources import mibgas, omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

CAPTURE = datetime(2026, 12, 22, 12, tzinfo=UTC)
DAY = date(2025, 3, 30)


@contextmanager
def database():
    with TemporaryDirectory() as directory:
        store = SQLiteStore(Path(directory) / 'coverage.sqlite3')
        store.initialize()
        yield store


def rows_for(day):
    for source, indicator, zone, unit, required, intervals in series_catalog():
        value = 20 if indicator == 'wind_pv_forecast_d1' else 10
        for start, end in intervals(day):
            yield Observation(source, indicator, zone, unit, start, end, value, CAPTURE)


def series(report, indicator, zone):
    return next(s for s in report['series'] if s['indicator'] == indicator and s['zone'] == zone)


with description('Stored data coverage'):
    with it('reports absent series even in an empty database'):
        with database() as store:
            report = coverage_report(store, DAY, DAY, cutoff=CAPTURE)
            assert len(report['series']) == 21
            assert report['required_missing'] == 23 * 6
            assert report['optional_missing'] == 15
            assert not report['required_complete']
            assert report['renewable_check']['not_compared'] == 23

    with it('counts exact hourly and quarter-hourly intervals across transitions'):
        for day, prices, hours in [(DAY, 23, 23), (date(2025, 9, 30), 24, 24),
                                   (date(2025, 10, 1), 96, 24), (date(2025, 10, 26), 100, 25),
                                   (date(2026, 3, 29), 92, 23)]:
            with database() as store:
                store.save(rows_for(day))
                report = coverage_report(store, day, day, cutoff=CAPTURE)
                assert report['required_complete'] and report['optional_missing'] == 0
                assert series(report, omie.INDICATOR, 'ES')['present'] == prices
                assert report['renewable_check']['compared'] == hours
                assert report['renewable_check']['mismatch_count'] == 0

    with it('audits a multi-day range without borrowing gas or electric periods from adjacent dates'):
        start, end = date(2025, 9, 30), date(2025, 10, 1)
        with database() as store:
            for day in (start-timedelta(days=1), start, end, end+timedelta(days=1)):
                store.save(rows_for(day))
            report = coverage_report(store, start, end, cutoff=CAPTURE)
            assert report['days'] == 2 and report['required_complete']
            assert series(report, omie.INDICATOR, 'ES')['present'] == 120
            assert series(report, 'demand_forecast_d1', 'ES-PEN')['present'] == 48
            assert series(report, 'pvb_d1_auction_price', 'ES')['present'] == 2
            assert report['renewable_check']['compared'] == 48

    with it('counts unique latest versions rather than recaptures'):
        with database() as store:
            rows = list(rows_for(DAY))
            store.save(rows)
            later = CAPTURE + timedelta(hours=1)
            store.save(replace(row, retrieved_at=later) for row in rows)
            report = coverage_report(store, DAY, DAY, cutoff=later)
            assert series(report, omie.INDICATOR, 'ES')['present'] == 23
            assert report['required_complete'] and report['unexpected'] == 0
            assert not coverage_report(store, DAY, DAY, cutoff=CAPTURE-timedelta(seconds=1))['required_complete']

    with it('detects missing intervals, wrong units and negative forecasts'):
        with database() as store:
            rows = list(rows_for(DAY))
            demand = next(i for i, row in enumerate(rows) if row.indicator == 'demand_forecast_d1')
            rows[demand] = replace(rows[demand], value=-1)
            rows[0] = replace(rows[0], unit='invalid')
            rows.pop(1)
            store.save(rows)
            report = coverage_report(store, DAY, DAY, cutoff=CAPTURE)
            assert report['required_missing'] == 3 and report['unexpected'] == 2
            assert not report['required_complete']
            assert series(report, omie.INDICATOR, 'PT')['incomplete_days'][0]['missing'] == 2

    with it('treats missing gas prices as optional and uses the gas-day boundary'):
        day = date(2025, 3, 29)
        with database() as store:
            rows = list(rows_for(day))
            gas = next(row for row in rows if row.source == mibgas.SOURCE)
            assert gas.delivery_end - gas.delivery_start == timedelta(hours=23)
            store.save(row for row in rows if row.source != mibgas.SOURCE or row == gas)
            report = coverage_report(store, day, day, cutoff=CAPTURE)
            assert report['required_complete'] and report['optional_missing'] == 14
            assert series(report, gas.indicator, gas.zone)['present'] == 1

    with it('checks renewable agreement only where all three forecasts exist'):
        with database() as store:
            rows = list(rows_for(DAY))
            i = next(i for i, row in enumerate(rows) if row.indicator == 'wind_pv_forecast_d1')
            rows[i] = replace(rows[i], value=20.1)
            rows[i+1] = replace(rows[i+1], value=21)
            rows.pop(i+2)
            store.save(rows)
            report = coverage_report(store, DAY, DAY, cutoff=CAPTURE)
            check = report['renewable_check']
            assert check['compared'] == 22 and check['not_compared'] == 1
            assert check['mismatch_count'] == 1 and check['mismatches'][0]['difference'] == 1

    with it('rejects reversed date ranges and exposes JSON through the CLI'):
        with database() as store:
            try:
                coverage_report(store, DAY, DAY-timedelta(days=1), cutoff=CAPTURE)
            except ValueError:
                pass
            else:
                raise AssertionError('Expected invalid range')
            output = StringIO()
            with patch('guess_omie_price.cli.version', return_value='2.0.0.dev1'), redirect_stdout(output):
                assert main(['--db', str(store.path), 'coverage', '--from', str(DAY), '--to', str(DAY)]) == 0
            assert json.loads(output.getvalue())['required_missing'] == 138
