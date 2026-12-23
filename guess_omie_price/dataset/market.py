"""Deterministic electricity-market features from point-in-time price curves."""
from dataclasses import dataclass
from functools import lru_cache
from statistics import mean, pstdev

from guess_omie_price.dataset.selection import select_feature_versions
from guess_omie_price.sources import omie


@dataclass(frozen=True, slots=True)
class MarketMetric:
    suffix: str
    offsets: tuple[int, ...]
    aggregation: str
    unit: str = omie.UNIT


METRICS = (
    MarketMetric('lag2', (-2,), 'mean'),
    MarketMetric('lag7', (-7,), 'mean'),
    *(MarketMetric(f'rolling_{kind}_{days}d', tuple(range(-days, 0)), f'daily_{kind}')
      for days in (3, 7, 14) for kind in ('mean', 'std')),
    MarketMetric('change_1d', (-2, -1), 'daily_change'),
    MarketMetric('change_7d', (-8, -1), 'daily_change'),
    *(MarketMetric(f'lag1_{kind}', (-1,), kind)
      for kind in ('min', 'max', 'range', 'std')),
    MarketMetric('lag1_negative_share', (-1,), 'negative_share', '1'),
    MarketMetric('lag1_zero_share', (-1,), 'zero_share', '1'),
)
LOOKBACK_DAYS = max(-offset for metric in METRICS for offset in metric.offsets)


def calculate(metric, curves):
    """Aggregate complete curves only; rolling statistics weight days equally."""
    daily = [curves[offset] for offset in metric.offsets]
    if not all(daily):
        return None
    if metric.aggregation.startswith('daily_'):
        averages = [mean(values) for values in daily]
        if metric.aggregation == 'daily_mean':
            return mean(averages)
        if metric.aggregation == 'daily_std':
            return pstdev(averages)
        if metric.aggregation == 'daily_change':
            return averages[-1] - averages[0]
    values = daily[0]
    if metric.aggregation == 'mean':
        return mean(values)
    if metric.aggregation == 'min':
        return min(values)
    if metric.aggregation == 'max':
        return max(values)
    if metric.aggregation == 'range':
        return max(values) - min(values)
    if metric.aggregation == 'std':
        return pstdev(values)
    if metric.aggregation == 'negative_share':
        return sum(value < 0 for value in values) / len(values)
    if metric.aggregation == 'zero_share':
        return sum(value == 0 for value in values) / len(values)
    raise ValueError(f'Unsupported market aggregation: {metric.aggregation}')


class PriceHistory:
    """Reuse raw candidates, never a selection made at another prediction cutoff.

    The cache lives only for one dataset build. Reusing immutable evidence
    objects also limits memory growth when rolling windows overlap.
    """
    def __init__(self, store):
        self.versions = lru_cache(maxsize=2 * (LOOKBACK_DAYS + 2))(store.versions)
        self._intern = lru_cache(maxsize=8192)(lambda selected: selected)

    def select(self, *args, **kwargs):
        return tuple(self._intern(item) for item in select_feature_versions(self, *args, **kwargs))
