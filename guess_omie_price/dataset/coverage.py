"""Audit stored delivery coverage, independently of forecasting availability."""
from collections import defaultdict
from datetime import UTC, datetime
from math import isclose

from guess_omie_price.sources import esios, mibgas, omie
from guess_omie_price.sources.base import as_utc

RENEWABLE_ABS_TOL = 0.11  # MWh; allow independent rounding to tenths.


def series_catalog():
    for zone in omie.ZONES:
        yield omie.SOURCE, omie.INDICATOR, zone, omie.UNIT, True, omie.delivery_intervals
    for indicator in esios.INDICATORS.values():
        yield esios.SOURCE, indicator, esios.ZONE, esios.UNIT, True, esios.hourly_intervals
    indicators = [*mibgas.INDEX_COLUMNS.values(), *mibgas.IMBALANCE_COLUMNS.values(),
                  *(f'pvb_d{lead}_{suffix}' for lead in mibgas.PRODUCTS.values()
                    for suffix in mibgas.TRADE_COLUMNS.values())]
    for indicator in indicators:
        yield mibgas.SOURCE, indicator, mibgas.ZONE, mibgas.UNIT, False, _gas_intervals


def _gas_intervals(day):
    return [mibgas.gas_interval(day)]


def _series_coverage(store, days, cutoff, entry):
    source, indicator, zone, unit, required, intervals = entry
    expected = {day: set(intervals(day)) for day in days}
    # Query once per series instead of opening a connection for every day.
    start = min(expected[days[0]])[0]
    end = max(expected[days[-1]])[1]
    rows = store.as_of(source, indicator, zone, cutoff,
                       delivery_from=start, delivery_to=end)
    observed = defaultdict(dict)
    unexpected = defaultdict(int)
    for row in rows:
        day = row.delivery_start.astimezone(omie.MARKET_TZ).date()
        interval = (row.delivery_start, row.delivery_end)
        if (row.unit != unit or interval not in expected.get(day, ())
                or (source == esios.SOURCE and row.value < 0)):
            unexpected[day] += 1
        else:
            observed[day][interval] = row.value

    total = sum(map(len, expected.values()))
    present = sum(map(len, observed.values()))
    details = []
    for day in days:
        missing = expected[day] - observed[day].keys()
        if missing or unexpected[day]:
            details.append({'date': day.isoformat(), 'expected': len(expected[day]),
                            'present': len(observed[day]), 'missing': len(missing),
                            'unexpected': unexpected[day]})
    report = {'source': source, 'indicator': indicator, 'zone': zone, 'unit': unit,
              'required': required, 'expected': total, 'present': present,
              'missing': total - present, 'unexpected': sum(unexpected.values()),
              'coverage_pct': round(100 * present / total, 2),
              'complete_days': len(days) - len(details), 'incomplete_days': details}
    return report, observed


def _renewable_check(forecasts, days):
    wind, pv, combined = (forecasts[name] for name in
                          ('wind_forecast_d1', 'pv_forecast_d1', 'wind_pv_forecast_d1'))
    mismatches = []
    compared = 0
    for day in days:
        common = wind[day].keys() & pv[day].keys() & combined[day].keys()
        for interval in sorted(common):
            compared += 1
            calculated = wind[day][interval] + pv[day][interval]
            reported = combined[day][interval]
            if not isclose(calculated, reported, rel_tol=0, abs_tol=RENEWABLE_ABS_TOL):
                mismatches.append({'delivery_start': interval[0].isoformat(),
                                   'calculated': calculated, 'reported': reported,
                                   'difference': reported - calculated})
    expected = sum(len(esios.hourly_intervals(day)) for day in days)
    return {'absolute_tolerance_mwh': RENEWABLE_ABS_TOL, 'compared': compared,
            'not_compared': expected - compared, 'mismatch_count': len(mismatches),
            'mismatches': mismatches}


def coverage_report(store, start, end, *, cutoff=None):
    """Count valid unique intervals in latest available stored versions.

    This is an acquisition audit, not a reconstruction or a proof that values
    were available before a historical prediction deadline. Missing gas prices
    are informational; invalid intervals/units remain errors for every series.
    """
    days = list(omie.delivery_dates(start, end))
    cutoff = as_utc(cutoff if cutoff is not None else datetime.now(UTC))
    series = []
    forecasts = {}
    for entry in series_catalog():
        report, observed = _series_coverage(store, days, cutoff, entry)
        series.append(report)
        if entry[0] == esios.SOURCE and entry[1] != 'demand_forecast_d1':
            forecasts[entry[1]] = observed
    required_missing = sum(s['missing'] for s in series if s['required'])
    optional_missing = sum(s['missing'] for s in series if not s['required'])
    unexpected = sum(s['unexpected'] for s in series)
    renewable = _renewable_check(forecasts, days)
    return {'from': start.isoformat(), 'to': end.isoformat(), 'days': len(days),
            'as_of': cutoff.isoformat(), 'required_missing': required_missing,
            'optional_missing': optional_missing, 'unexpected': unexpected,
            'required_complete': required_missing == 0 and unexpected == 0,
            'renewable_check': renewable, 'series': series}
