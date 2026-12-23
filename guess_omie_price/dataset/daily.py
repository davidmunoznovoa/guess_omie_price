"""Daily supervised samples with separate point-in-time inputs and labels."""
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from statistics import mean

from guess_omie_price.dataset.availability import POLICIES, POLICY_VERSION, prediction_cutoff
from guess_omie_price.dataset.selection import SelectedObservation, select_feature_versions
from guess_omie_price.dataset import energy, market, seasonality
from guess_omie_price.sources import esios, mibgas, omie
from guess_omie_price.sources.base import Observation, as_utc

DATASET_VERSION = '5'


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    name: str
    source: str
    indicator: str
    zone: str
    unit: str
    delivery_offset: int
    aggregation: str
    required: bool
    delivery_offsets: tuple[int, ...] | None = None
    output_unit: str | None = None
    dependencies: tuple[energy.Dependency, ...] | None = None


def feature_catalog(*, include_market=False, include_energy=False, include_calendar=False) -> tuple[FeatureSpec, ...]:
    """Stable base columns, optionally extended with market, energy and calendar inputs."""
    features = [
        FeatureSpec(f'omie_{zone.lower()}_lag1', omie.SOURCE, omie.INDICATOR,
                    zone, omie.UNIT, -1, 'mean', True)
        for zone in ('ES', 'PT')
    ]
    features.extend(
        FeatureSpec(indicator, esios.SOURCE, indicator, esios.ZONE, esios.UNIT,
                    0, 'sum', True)
        for indicator in esios.INDICATORS.values()
    )
    # Delivery-labelled final indices and imbalance prices for D-1.
    for indicator in (*mibgas.INDEX_COLUMNS.values(), *mibgas.IMBALANCE_COLUMNS.values()):
        features.append(FeatureSpec(f'{indicator}_lag1', mibgas.SOURCE, indicator,
                                    mibgas.ZONE, mibgas.UNIT, -1, 'value', False))
    for lead in (1, 2, 3):
        for kind in ('auction', 'reference', 'last'):
            indicator = f'pvb_d{lead}_{kind}_price'
            # D+1 session close on D-1 is not known at the prediction deadline.
            # Use the preceding session (delivery D-1), not its eventual close.
            offset = -1 if lead == 1 and kind != 'auction' else 0
            name = f'{indicator}_lag1' if offset else indicator
            features.append(FeatureSpec(name, mibgas.SOURCE, indicator,
                                        mibgas.ZONE, mibgas.UNIT, offset, 'value', False))
    if include_market:
        for zone in ('ES', 'PT'):
            for metric in market.METRICS:
                features.append(FeatureSpec(
                    f'omie_{zone.lower()}_{metric.suffix}', omie.SOURCE,
                    omie.INDICATOR, zone, omie.UNIT, max(metric.offsets),
                    metric.aggregation, False, metric.offsets, metric.unit))
    if include_energy:
        for metric in energy.METRICS:
            source = esios if metric.source == esios.SOURCE else mibgas
            offsets = tuple(sorted({d.delivery_offset for d in metric.dependencies}))
            features.append(FeatureSpec(
                metric.name, metric.source, metric.dependencies[0].indicator,
                source.ZONE, source.UNIT, max(offsets), metric.operation, False,
                offsets, metric.unit, metric.dependencies))
    if include_calendar:
        for metric in seasonality.METRICS:
            features.append(FeatureSpec(metric.name, seasonality.SOURCE, metric.indicator,
                                        metric.zone, metric.unit, 0, metric.operation, False))
    return tuple(features)


@dataclass(frozen=True, slots=True)
class Quality:
    expected: int
    present: int
    unexpected: int
    reconstructed: int = 0

    @property
    def missing(self):
        return self.expected - self.present

    @property
    def complete(self):
        return self.missing == 0 and self.unexpected == 0

    def to_dict(self):
        return {**asdict(self), 'missing': self.missing, 'complete': self.complete}


@dataclass(frozen=True, slots=True)
class FeatureValue:
    value: float | None
    quality: Quality
    selected: tuple[SelectedObservation, ...]


@dataclass(frozen=True, slots=True)
class TargetValue:
    value: float | None
    quality: Quality
    observations: tuple[Observation, ...]


@dataclass(frozen=True, slots=True)
class DailyRow:
    day: date
    cutoff: datetime
    features: dict[str, FeatureValue]
    target: TargetValue
    required_missing: tuple[str, ...]
    optional_missing: tuple[str, ...]

    @property
    def complete(self):
        return not self.required_missing and self.target.value is not None

    @property
    def reconstructed(self):
        return any(f.value is not None and f.quality.reconstructed for f in self.features.values())

    def to_dict(self, *, include_evidence=False):
        result = {
            'date': self.day.isoformat(),
            'cutoff': self.cutoff.isoformat(),
            'features': {name: feature.value for name, feature in self.features.items()},
            'target_eur_mwh': self.target.value,
            'required_missing': list(self.required_missing),
            'optional_missing': list(self.optional_missing),
            'complete': self.complete,
            'reconstructed': self.reconstructed,
            'quality': {name: f.quality.to_dict() for name, f in self.features.items()},
            'target_quality': self.target.quality.to_dict(),
        }
        if include_evidence:
            result['feature_evidence'] = {
                name: [{'observation': _observation_dict(s.observation),
                        'availability': {**asdict(s.availability),
                                         'effective_at': s.availability.effective_at.isoformat()}}
                       for s in feature.selected]
                for name, feature in self.features.items()
            }
            result['target_evidence'] = [_observation_dict(o) for o in self.target.observations]
        return result


def _observation_dict(obs):
    result = asdict(obs)
    for name in ('delivery_start', 'delivery_end', 'retrieved_at', 'published_at', 'source_updated_at'):
        if result[name] is not None:
            result[name] = result[name].isoformat()
    result['available_at'] = obs.available_at.isoformat()
    return result


@dataclass(frozen=True, slots=True)
class DailyDataset:
    start: date
    end: date
    snapshot_at: datetime
    clock: time
    policy: str
    catalog: tuple[FeatureSpec, ...]
    rows: tuple[DailyRow, ...]
    calendar_metadata: dict | None = None

    def summary(self):
        return {
            'days': len(self.rows),
            'complete_days': sum(row.complete for row in self.rows),
            'incomplete_days': sum(not row.complete for row in self.rows),
            'required_feature_missing_days': sum(bool(row.required_missing) for row in self.rows),
            'target_missing_days': sum(row.target.value is None for row in self.rows),
            'complete_reconstructed_days': sum(row.complete and row.reconstructed for row in self.rows),
            'missing_by_feature': {
                spec.name: sum(row.features[spec.name].value is None for row in self.rows)
                for spec in self.catalog
            },
        }

    def to_dict(self, *, summary_only=False, include_evidence=False):
        result = {
            'dataset_version': DATASET_VERSION,
            'policy_version': POLICY_VERSION,
            'policy': self.policy,
            'snapshot_at': self.snapshot_at.isoformat(),
            'cutoff_local': self.clock.isoformat(),
            'timezone': 'Europe/Madrid',
            'from': self.start.isoformat(),
            'to': self.end.isoformat(),
            'target': {'source': omie.SOURCE, 'indicator': omie.INDICATOR,
                       'zone': 'ES', 'unit': omie.UNIT, 'aggregation': 'mean',
                       'version_selection': 'highest_revision_at_snapshot'},
            'feature_catalog': [asdict(spec) for spec in self.catalog],
            'summary': self.summary(),
        }
        if self.calendar_metadata is not None:
            result['calendar_metadata'] = self.calendar_metadata
        if not summary_only:
            result['rows'] = [row.to_dict(include_evidence=include_evidence) for row in self.rows]
        return result


def _intervals(spec, day):
    delivery = day + timedelta(days=spec.delivery_offset)
    if spec.source == omie.SOURCE:
        return omie.delivery_intervals(delivery)
    if spec.source == esios.SOURCE:
        return esios.hourly_intervals(delivery)
    return [mibgas.gas_interval(delivery)]


def _quality(rows, expected, *, nonnegative=False, reconstructed=()):
    valid = set()
    unexpected = 0
    for row in rows:
        key = (row.delivery_start, row.delivery_end)
        if key not in expected or key in valid or (nonnegative and row.value < 0):
            unexpected += 1
        else:
            valid.add(key)
    return Quality(len(expected), len(valid), unexpected,
                   sum(key in valid for key in reconstructed))


def _feature(store, spec, day, snapshot_at, policy, clock, *, price_history=None):
    intervals = _intervals(spec, day)
    if price_history is not None and spec.source == omie.SOURCE:
        select = price_history.select
    else:
        def select(*args, **kwargs):
            return select_feature_versions(store, *args, **kwargs)
    selected = tuple(select(
        spec.source, spec.indicator, spec.zone, spec.unit,
        delivery_day=day, delivery_from=intervals[0][0], delivery_to=intervals[-1][1],
        snapshot_at=snapshot_at, policy=policy, clock=clock))
    rows = [s.observation for s in selected]
    quality = _quality(rows, set(intervals), nonnegative=spec.source == esios.SOURCE,
                       reconstructed=((s.observation.delivery_start, s.observation.delivery_end)
                                      for s in selected if s.availability.reconstructed))
    value = None
    if quality.complete:
        if spec.aggregation == 'sum':
            value = sum(row.value for row in rows)
        elif spec.aggregation == 'mean':
            value = mean(row.value for row in rows)
        else:
            value = rows[0].value
    return FeatureValue(value, quality, selected)


def _market_features(store, features, day, snapshot, policy, clock, price_history):
    for zone in ('ES', 'PT'):
        prefix = f'omie_{zone.lower()}'
        daily = {-1: features[f'{prefix}_lag1']}
        # Every historical curve is selected at this row's cutoff, not its
        # original prediction cutoff and never from retrospective labels.
        for offset in range(-market.LOOKBACK_DAYS, -1):
            spec = FeatureSpec('', omie.SOURCE, omie.INDICATOR, zone, omie.UNIT,
                               offset, 'mean', False)
            daily[offset] = _feature(store, spec, day, snapshot, policy, clock,
                                     price_history=price_history)
        curves = {offset: tuple(s.observation.value for s in feature.selected)
                  if feature.quality.complete else ()
                  for offset, feature in daily.items()}
        for metric in market.METRICS:
            dependencies = [daily[offset] for offset in metric.offsets]
            quality = Quality(*(sum(getattr(f.quality, attr) for f in dependencies)
                                for attr in ('expected', 'present', 'unexpected', 'reconstructed')))
            value = market.calculate(metric, curves) if quality.complete else None
            evidence = tuple(s for f in dependencies for s in f.selected)
            features[f'{prefix}_{metric.suffix}'] = FeatureValue(value, quality, evidence)


def _energy_features(features, base_catalog, day, snapshot, policy, clock, gas_history):
    # Reuse the exact selected base inputs; only missing historical dependencies
    # require new selection, always at this row's cutoff.
    inputs = {(s.source, s.indicator, s.delivery_offset): features[s.name]
              for s in base_catalog}
    for metric in energy.METRICS:
        dependencies = []
        for dep in metric.dependencies:
            key = (metric.source, dep.indicator, dep.delivery_offset)
            if key not in inputs:
                # All forecast dependencies are already in the base catalog.
                if metric.source != mibgas.SOURCE:
                    raise ValueError(f'Unknown forecast dependency: {dep.indicator}')
                spec = FeatureSpec('', metric.source, dep.indicator, mibgas.ZONE,
                                   mibgas.UNIT, dep.delivery_offset, 'value', False)
                inputs[key] = _feature(gas_history, spec, day, snapshot, policy, clock)
            dependencies.append(inputs[key])
        quality = Quality(*(sum(getattr(f.quality, attr) for f in dependencies)
                            for attr in ('expected', 'present', 'unexpected', 'reconstructed')))
        evidence = tuple(s for f in dependencies for s in f.selected)
        value = None
        if quality.complete:
            curves = [tuple(s.observation for s in f.selected) for f in dependencies]
            value = energy.calculate(metric, curves)
        features[metric.name] = FeatureValue(value, quality, evidence)


def _target(store, day, snapshot_at):
    """Retrospective label, never assessed or selected as an input feature."""
    intervals = omie.delivery_intervals(day)
    versions = store.versions(omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
                              delivery_from=intervals[0][0], delivery_to=intervals[-1][1],
                              snapshot_at=snapshot_at)
    latest = {}
    for obs in versions:
        key = (obs.delivery_start, obs.delivery_end)
        if key not in latest or (obs.source_revision or 0, obs.available_at) > (
                latest[key].source_revision or 0, latest[key].available_at):
            latest[key] = obs
    rows = tuple(latest[key] for key in sorted(latest))
    quality = _quality(rows, set(intervals))
    value = omie.daily_price(rows, day, 'ES') if quality.complete else None
    return TargetValue(value, quality, rows)


def build_daily_dataset(store, start: date, end: date, *, snapshot_at: datetime,
                        policy: str = 'strict', clock: time = time(12, 35),
                        include_market: bool = False,
                        include_energy: bool = False,
                        include_calendar: bool = False) -> DailyDataset:
    """One row per requested day, including incomplete days without imputation.

    Complete means required inputs and retrospective label exist. It does not
    establish that a previous label version was available to train a model
    at a later historical cutoff; the backtest must enforce that separately.
    """
    if policy not in POLICIES:
        raise ValueError(f'Unsupported availability policy: {policy}')
    snapshot = as_utc(snapshot_at)
    if start > end:
        raise ValueError('Start date must not follow end date')
    if snapshot < prediction_cutoff(end, clock):
        raise ValueError('Snapshot cannot precede the last prediction cutoff')
    base_catalog = feature_catalog()
    catalog = feature_catalog(include_market=include_market, include_energy=include_energy,
                              include_calendar=include_calendar)
    calendar_metadata = seasonality.metadata() if include_calendar else None
    history = market.PriceHistory(store) if include_market else None
    gas_history = energy.GasHistory(store) if include_energy else None
    rows = []
    for day in omie.delivery_dates(start, end):
        features = {spec.name: _feature(
                        gas_history if include_energy and spec.source == mibgas.SOURCE else store,
                        spec, day, snapshot, policy, clock,
                                        price_history=history)
                    for spec in base_catalog}
        if include_market:
            _market_features(store, features, day, snapshot, policy, clock, history)
        if include_energy:
            _energy_features(features, base_catalog, day, snapshot, policy, clock, gas_history)
        if include_calendar:
            # No source observations exist for deterministic calendar variables.
            features.update({name: FeatureValue(value, Quality(0, 0, 0), ())
                             for name, value in seasonality.calculate(day).items()})
        required = tuple(spec.name for spec in catalog
                         if spec.required and features[spec.name].value is None)
        optional = tuple(spec.name for spec in catalog
                         if not spec.required and features[spec.name].value is None)
        rows.append(DailyRow(day, prediction_cutoff(day, clock), features,
                             _target(store, day, snapshot), required, optional))
    return DailyDataset(start, end, snapshot, clock, policy, catalog, tuple(rows),
                        calendar_metadata)
