"""Deterministic fundamental features from temporally selected energy inputs."""
from dataclasses import dataclass
from functools import lru_cache
from statistics import mean, pstdev

from guess_omie_price.sources import esios, mibgas

DEMAND = 'demand_forecast_d1'
WIND = 'wind_forecast_d1'
PV = 'pv_forecast_d1'
RENEWABLE = 'wind_pv_forecast_d1'
AUCTION = 'pvb_d1_auction_price'


@dataclass(frozen=True, slots=True)
class Dependency:
    indicator: str
    delivery_offset: int = 0


@dataclass(frozen=True, slots=True)
class EnergyMetric:
    name: str
    source: str
    dependencies: tuple[Dependency, ...]
    operation: str
    unit: str


def forecast(name, indicators, operation, unit):
    return EnergyMetric(name, esios.SOURCE, tuple(Dependency(i) for i in indicators),
                        operation, unit)


def gas(name, dependencies, operation):
    return EnergyMetric(name, mibgas.SOURCE, tuple(Dependency(*d) for d in dependencies),
                        operation, mibgas.UNIT)


FORECAST_METRICS = (
    *(forecast(f'esios_{name}_mean_mw', (indicator,), 'power_mean', 'MW')
      for name, indicator in (('demand', DEMAND), ('wind', WIND), ('pv', PV),
                              ('wind_pv', RENEWABLE))),
    forecast('esios_residual_energy_mwh', (DEMAND, RENEWABLE), 'residual_sum', 'MWh'),
    forecast('esios_residual_mean_mw', (DEMAND, RENEWABLE), 'residual_mean', 'MW'),
    *(forecast(f'esios_{name}_share', (DEMAND, indicator), 'share', '1')
      for name, indicator in (('wind', WIND), ('pv', PV), ('wind_pv', RENEWABLE))),
    *(forecast(f'esios_{name}_{stat}', indicators, f'{operation}_{stat}', unit)
      for name, indicators, operation in (('demand', (DEMAND,), 'power'),
                                            ('residual', (DEMAND, RENEWABLE), 'residual'))
      for stat, unit in (('min', 'MW'), ('max', 'MW'), ('std', 'MW'),
                         ('ramp_up', 'MW/h'), ('ramp_down', 'MW/h'))),
    forecast('esios_residual_evening_minus_midday_mw', (DEMAND, RENEWABLE),
             'residual_evening_minus_midday', 'MW'),
)
GAS_METRICS = (
    *(gas(f'{AUCTION}_lag{lag}', ((AUCTION, -lag),), 'value') for lag in (1, 7)),
    *(gas(f'{AUCTION}_rolling_{kind}_{days}d',
          ((AUCTION, offset) for offset in range(1-days, 1)), kind)
      for days in (3, 7) for kind in ('mean', 'std')),
    gas(f'{AUCTION}_change_1d', ((AUCTION, 0), (AUCTION, -1)), 'difference'),
    *(gas(f'pvb_d1_auction_minus_d{lead}_{kind}',
          ((AUCTION, 0), (f'pvb_d{lead}_{kind}_price', 0)), 'difference')
      for lead in (2, 3) for kind in ('auction', 'reference')),
    gas('pvb_d2_reference_minus_d3_reference',
        (('pvb_d2_reference_price', 0), ('pvb_d3_reference_price', 0)), 'difference'),
    gas('pvb_d1_auction_minus_api_lag1', ((AUCTION, 0), ('pvb_api_day_ahead', -1)),
        'difference'),
)
METRICS = FORECAST_METRICS + GAS_METRICS


def _powers(rows):
    return [r.value / ((r.delivery_end-r.delivery_start).total_seconds()/3600) for r in rows]


def calculate(metric, curves):
    """Curves must already be complete, validated and sorted by UTC interval."""
    if not all(curves):
        return None
    op = metric.operation
    if metric.source == mibgas.SOURCE:
        values = [rows[0].value for rows in curves]
        if op == 'value':
            return values[0]
        if op == 'mean':
            return mean(values)
        if op == 'std':
            return pstdev(values)
        if op == 'difference':
            return values[0] - values[1]
        raise ValueError(f'Unsupported gas aggregation: {op}')
    if op == 'share':
        demand = sum(r.value for r in curves[0])
        return sum(r.value for r in curves[1]) / demand if demand > 0 else None
    if op.startswith('residual_'):
        # Align the same UTC intervals, including both repeated local hours.
        for a, b in zip(*curves, strict=True):
            if (a.delivery_start, a.delivery_end) != (b.delivery_start, b.delivery_end):
                raise ValueError('Forecast intervals do not align')
        if op == 'residual_sum':
            return sum(a.value-b.value for a, b in zip(*curves, strict=True))
        values = [a-b for a, b in zip(*map(_powers, curves), strict=True)]
        stat = op.removeprefix('residual_')
    else:
        values = _powers(curves[0])
        stat = op.removeprefix('power_')
    if stat == 'mean':
        return mean(values)
    if stat == 'min':
        return min(values)
    if stat == 'max':
        return max(values)
    if stat == 'std':
        return pstdev(values)
    if stat in ('ramp_up', 'ramp_down'):
        # ESIOS input periods are consecutive one-hour UTC intervals.
        ramps = [b-a for a, b in zip(values, values[1:])]
        return max(0., max(ramps) if stat == 'ramp_up' else -min(ramps))
    if stat == 'evening_minus_midday':
        hours = [r.delivery_start.astimezone(esios.TZ).hour for r in curves[0]]
        midday = [v for h, v in zip(hours, values, strict=True) if 12 <= h < 16]
        evening = [v for h, v in zip(hours, values, strict=True) if 18 <= h < 22]
        return mean(evening)-mean(midday) if midday and evening else None
    raise ValueError(f'Unsupported forecast aggregation: {op}')


class GasHistory:
    """Cache raw versions across overlapping gas windows, not selected values."""
    def __init__(self, store):
        self.versions = lru_cache(maxsize=64)(store.versions)
