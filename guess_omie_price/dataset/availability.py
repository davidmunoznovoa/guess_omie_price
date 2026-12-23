"""Explicit temporal policies; reconstructed times are never publication evidence."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from guess_omie_price.sources.base import Observation, as_utc

TZ = ZoneInfo('Europe/Madrid')
POLICY_VERSION = '2'
POLICIES = ('strict', 'reconstructed')
ESIOS_INDICATORS = frozenset(('demand_forecast_d1', 'wind_forecast_d1',
                              'pv_forecast_d1', 'wind_pv_forecast_d1'))
GAS_INDICES = frozenset(('pvb_api_day_ahead', 'pvb_lpi_day_ahead'))
GAS_SESSION_RULES = {f'pvb_d{lead}_{kind}_price': (lead, kind)
                     for lead in (1, 2, 3)
                     for kind in ('auction', 'reference', 'last')}


def local_at(day: date, clock: time) -> datetime:
    return as_utc(datetime.combine(day, clock, TZ))


def prediction_cutoff(delivery_day: date, clock: time = time(12, 35)) -> datetime:
    """D-1 local cutoff, with a default five-minute margin before 12:40."""
    if clock.tzinfo is not None or not time.min <= clock < time(12, 40):
        raise ValueError('Cutoff must be a naive local time before 12:40')
    return local_at(delivery_day - timedelta(days=1), clock)


@dataclass(frozen=True, slots=True)
class Availability:
    effective_at: datetime
    rule: str
    reconstructed: bool


def _reconstruct(obs: Observation) -> Availability | None:
    """Only explicitly supported series; all rules are assumptions, not facts."""
    day = obs.delivery_start.astimezone(TZ).date()
    previous = day - timedelta(days=1)
    if (obs.source, obs.indicator, obs.unit) == ('OMIE', 'day_ahead_price', 'EUR/MWh') and obs.zone in ('ES', 'PT'):
        effective = local_at(day, time.min)
        if obs.source_revision is not None:
            if not obs.source_catalog_modified_at:
                return None
            try:
                modified = datetime.fromisoformat(obs.source_catalog_modified_at)
            except ValueError:
                return None
            if modified.tzinfo is not None:
                return None
            # The catalog's timezone and publication semantics are not proven.
            # Use the next local midnight, rather than backdating to the hour.
            effective = max(effective, local_at(modified.date() + timedelta(days=1), time.min))
            if effective > obs.retrieved_at:
                return None
            return Availability(effective, 'omie-catalog-modified-next-midnight', True)
        return Availability(effective, 'omie-delivery-midnight', True)
    if (obs.source, obs.zone, obs.unit) == ('ESIOS', 'ES-PEN', 'MWh') and obs.indicator in ESIOS_INDICATORS:
        updated = obs.source_updated_at
        if updated is None or updated > obs.retrieved_at or updated.astimezone(TZ).date() != previous:
            return None
        effective = max(local_at(previous, time(11)), updated)
        return Availability(effective, 'esios-d1-schedule-and-update', True)
    if (obs.source, obs.zone, obs.unit) == ('MIBGAS', 'ES', 'EUR/MWh'):
        if obs.indicator in GAS_INDICES:
            return Availability(local_at(day, time.min), 'mibgas-da-index-delivery-midnight', True)
        if obs.indicator in GAS_SESSION_RULES:
            lead, kind = GAS_SESSION_RULES[obs.indicator]
            session = day - timedelta(days=lead)
            if kind == 'auction':
                return Availability(local_at(session, time(10)), 'mibgas-session-auction-10', True)
            return Availability(local_at(session + timedelta(days=1), time.min),
                                'mibgas-session-close-next-midnight', True)
    return None


def assess_availability(obs: Observation, cutoff: datetime, policy: str = 'strict', *,
                        snapshot_at: datetime | None = None) -> Availability | None:
    """Return the eligible version's temporal evidence, or None.

    This checks availability only, not whether an indicator is a valid feature.
    In particular, the target day's OMIE price must never be an input feature.
    The optional snapshot bounds retrievals even when publication is known.
    """
    if policy not in POLICIES:
        raise ValueError(f'Unsupported availability policy: {policy}')
    cutoff = as_utc(cutoff)
    if snapshot_at is not None and obs.retrieved_at > as_utc(snapshot_at):
        return None
    if obs.available_at <= cutoff:
        rule = 'verified-publication' if obs.published_at is not None else 'recorded-retrieval'
        return Availability(obs.available_at, rule, False)
    # Never override an actual publication timestamp with a theoretical rule.
    if policy == 'strict' or obs.published_at is not None:
        return None
    decision = _reconstruct(obs)
    if decision is not None and decision.effective_at <= cutoff:
        return decision
    return None
