"""Select feature versions without looking past the prediction deadline."""
from dataclasses import dataclass
from datetime import date, datetime, time

from guess_omie_price.dataset.availability import (
    POLICIES, Availability, assess_availability, local_at, prediction_cutoff,
)
from guess_omie_price.sources.base import Observation, as_utc


@dataclass(frozen=True, slots=True)
class SelectedObservation:
    observation: Observation
    availability: Availability


def _prefer(candidate: SelectedObservation, current: SelectedObservation) -> bool:
    """Prefer known evidence; use conservative ties for reconstructed versions."""
    a, b = candidate.availability, current.availability
    if a.reconstructed != b.reconstructed:
        return not a.reconstructed
    if a.effective_at != b.effective_at:
        return a.effective_at > b.effective_at
    x, y = candidate.observation, current.observation
    if a.rule == b.rule == 'esios-d1-schedule-and-update':
        if x.source_updated_at != y.source_updated_at:
            return x.source_updated_at > y.source_updated_at
    # A theoretical instant shared by multiple versions does not establish
    # which revision was known then. Prefer the earliest captured candidate.
    return x.retrieved_at < y.retrieved_at


def select_feature_versions(store, source: str, indicator: str, zone: str, unit: str, *,
                            delivery_day: date, delivery_from: datetime,
                            delivery_to: datetime, snapshot_at: datetime,
                            policy: str = 'strict',
                            clock: time = time(12, 35)) -> list[SelectedObservation]:
    """Select at most one eligible version per interval for predicting delivery_day.

    The caller fixes the snapshot across the experiment. Windows describe
    delivery, not publication; missing intervals remain absent. The target
    and future OMIE prices (both zones) cannot be requested as features.
    Other feature suitability and expected interval validation belong to the
    dataset builder. No target labels are selected by this function.
    """
    if policy not in POLICIES:
        raise ValueError(f'Unsupported availability policy: {policy}')
    cutoff = prediction_cutoff(delivery_day, clock)
    start, end = as_utc(delivery_from), as_utc(delivery_to)
    snapshot = as_utc(snapshot_at)
    if start >= end:
        raise ValueError('Delivery window must be positive')
    if source == 'OMIE' and indicator == 'day_ahead_price':
        if end > local_at(delivery_day, time.min):
            raise ValueError('Target-day and future OMIE prices cannot be features')

    selected = {}
    for obs in store.versions(source, indicator, zone, unit, delivery_from=start,
                              delivery_to=end, snapshot_at=snapshot):
        decision = assess_availability(obs, cutoff, policy, snapshot_at=snapshot)
        if decision is None:
            continue
        key = (obs.delivery_start, obs.delivery_end)
        candidate = SelectedObservation(obs, decision)
        if key not in selected or _prefer(candidate, selected[key]):
            selected[key] = candidate
    return [selected[key] for key in sorted(selected)]
