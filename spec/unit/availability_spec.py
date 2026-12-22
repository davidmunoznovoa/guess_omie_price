from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

from mamba import description, it

from guess_omie_price.dataset.availability import assess_availability, local_at, prediction_cutoff
from guess_omie_price.sources.base import Observation

DAY = date(2025, 10, 26)
CAPTURE = datetime(2026, 12, 22, 16, tzinfo=UTC)
CUTOFF = prediction_cutoff(DAY)


def row(source='OMIE', indicator='day_ahead_price', day=DAY, **kwargs):
    zone, unit, start_time = {'OMIE': ('ES', 'EUR/MWh', time.min),
                              'ESIOS': ('ES-PEN', 'MWh', time.min),
                              'MIBGAS': ('ES', 'EUR/MWh', time(6))}[source]
    start = local_at(day, start_time)
    end = local_at(day + timedelta(days=1), start_time) if source == 'MIBGAS' else start + timedelta(hours=1)
    return Observation(source, indicator, zone, unit, start, end, 42., CAPTURE, **kwargs)


with description('Dataset temporal availability'):
    with it('uses the preceding local day and handles both DST transitions'):
        assert prediction_cutoff(date(2025, 3, 30)) == datetime(2025, 3, 29, 11, 35, tzinfo=UTC)
        assert prediction_cutoff(date(2025, 3, 31)) == datetime(2025, 3, 30, 10, 35, tzinfo=UTC)
        assert CUTOFF == datetime(2025, 10, 25, 10, 35, tzinfo=UTC)
        assert prediction_cutoff(date(2025, 10, 27)) == datetime(2025, 10, 26, 11, 35, tzinfo=UTC)

    with it('admits exact publication and retrieval inclusively under strict policy'):
        observed = replace(row(), retrieved_at=CUTOFF)
        assert assess_availability(observed, CUTOFF).rule == 'recorded-retrieval'
        published = row(published_at=CUTOFF)
        decision = assess_availability(published, CUTOFF)
        assert decision.rule == 'verified-publication' and not decision.reconstructed
        assert assess_availability(row(), CUTOFF) is None

    with it('never backdates an explicitly later publication'):
        observed = row(day=DAY - timedelta(days=1), published_at=CUTOFF + timedelta(seconds=1))
        assert assess_availability(observed, CUTOFF, 'reconstructed') is None

    with it('reconstructs previous OMIE delivery but not the target day'):
        observed = row(day=DAY - timedelta(days=1))
        decision = assess_availability(observed, CUTOFF, 'reconstructed')
        assert decision.reconstructed and decision.effective_at == local_at(DAY - timedelta(days=1), time.min)
        assert observed.retrieved_at == CAPTURE and observed.published_at is None
        assert assess_availability(row(), CUTOFF, 'reconstructed') is None

    with it('uses ESIOS schedule and update metadata conservatively'):
        previous = DAY - timedelta(days=1)
        observed = row('ESIOS', 'demand_forecast_d1', source_updated_at=local_at(previous, time(10, 50)))
        decision = assess_availability(observed, CUTOFF, 'reconstructed')
        assert decision.effective_at == local_at(previous, time(11))
        updated = local_at(previous, time(11, 30))
        assert assess_availability(replace(observed, source_updated_at=updated), CUTOFF, 'reconstructed').effective_at == updated
        for bad in (None, local_at(DAY, time(8)), CUTOFF + timedelta(seconds=1), local_at(previous - timedelta(days=1), time(10))):
            assert assess_availability(replace(observed, source_updated_at=bad), CUTOFF, 'reconstructed') is None

    with it('distinguishes morning auctions and end-of-session gas prices'):
        for lead in (1, 2, 3):
            day = DAY - timedelta(days=1) + timedelta(days=lead)
            for kind in ('auction', 'reference', 'last'):
                observed = row('MIBGAS', f'pvb_d{lead}_{kind}_price', day)
                decision = assess_availability(observed, CUTOFF, 'reconstructed')
                if kind == 'auction':
                    assert decision.effective_at == local_at(DAY - timedelta(days=1), time(10))
                else:
                    assert decision is None
        assert assess_availability(row('MIBGAS', 'pvb_d2_last_price'), CUTOFF, 'reconstructed').reconstructed

    with it('handles gas indices but does not infer imbalance or aggregate availability'):
        previous = DAY - timedelta(days=1)
        for indicator in ('pvb_api_day_ahead', 'pvb_lpi_day_ahead'):
            assert assess_availability(row('MIBGAS', indicator, previous), CUTOFF, 'reconstructed') is not None
            assert assess_availability(row('MIBGAS', indicator), CUTOFF, 'reconstructed') is None
        for indicator in ('mibgas_es_index', 'pvb_weighted_average_price', 'pvb_marginal_purchase_price', 'pvb_marginal_sales_price', 'unknown'):
            assert assess_availability(row('MIBGAS', indicator, previous), CUTOFF, 'reconstructed') is None

    with it('honors snapshot bounds and rejects invalid policies or naive cutoffs'):
        observed = row(day=DAY - timedelta(days=1))
        assert assess_availability(observed, CUTOFF, 'reconstructed', snapshot_at=CAPTURE - timedelta(seconds=1)) is None
        assert assess_availability(observed, CUTOFF, 'reconstructed', snapshot_at=CAPTURE) is not None
        for fn in (lambda: assess_availability(observed, CUTOFF, 'invalid'),
                   lambda: assess_availability(observed, CUTOFF.replace(tzinfo=None)),
                   lambda: prediction_cutoff(DAY, time(12, 40))):
            try:
                fn()
            except ValueError:
                pass
            else:
                raise AssertionError('Expected validation error')
