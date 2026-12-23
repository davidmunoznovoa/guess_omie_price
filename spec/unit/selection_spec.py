from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from mamba import description, it

from guess_omie_price.dataset.availability import TZ, local_at, prediction_cutoff
from guess_omie_price.dataset.selection import select_feature_versions
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = date(2025, 10, 26)
PREVIOUS = DAY - timedelta(days=1)
CUTOFF = prediction_cutoff(DAY)
CAPTURE = datetime(2026, 12, 22, 16, tzinfo=UTC)
START = local_at(DAY, time.min)
END = local_at(DAY + timedelta(days=1), time.min)


@contextmanager
def database():
    with TemporaryDirectory() as directory:
        store = SQLiteStore(Path(directory) / 'selection.sqlite3')
        store.initialize()
        yield store


def forecast(**changes):
    row = Observation('ESIOS', 'demand_forecast_d1', 'ES-PEN', 'MWh',
                      START, START + timedelta(hours=1), 42., CAPTURE,
                      source_updated_at=local_at(PREVIOUS, time(10, 50)))
    return replace(row, **changes)


def choose(store, *, row=None, start=START, end=END, snapshot=CAPTURE, policy='strict', clock=time(12, 35)):
    row = row if row is not None else forecast()
    return select_feature_versions(store, row.source, row.indicator, row.zone, row.unit,
                                   delivery_day=DAY, delivery_from=start, delivery_to=end,
                                   snapshot_at=snapshot, policy=policy, clock=clock)


def rejects(fn):
    try:
        fn()
    except ValueError:
        pass
    else:
        raise AssertionError('Expected validation error')


with description('Version selection for dataset features'):
    with it('loads all matching versions without collapsing them before applying the policy'):
        with database() as store:
            row = forecast()
            first = replace(row, retrieved_at=CAPTURE-timedelta(days=1), value=10.)
            later = replace(row, retrieved_at=CAPTURE+timedelta(days=1), value=99.)
            wrong_unit = replace(row, unit='kWh')
            crossing = replace(row, delivery_end=END+timedelta(hours=1))
            store.save([row, first, later, wrong_unit, crossing])
            rows = store.versions(row.source, row.indicator, row.zone, row.unit,
                                  delivery_from=START, delivery_to=END, snapshot_at=CAPTURE)
            assert rows == [first, row]

    with it('selects the latest strict version known at the inclusive cutoff'):
        with database() as store:
            old = forecast(retrieved_at=CUTOFF-timedelta(hours=1), value=10.)
            known = forecast(retrieved_at=CUTOFF, value=20.)
            late = forecast(retrieved_at=CUTOFF+timedelta(seconds=1), value=30.)
            store.save([old, known, late])
            result = choose(store)
            assert len(result) == 1 and result[0].observation == known
            assert result[0].availability.rule == 'recorded-retrieval'
            assert not result[0].availability.reconstructed

    with it('excludes versions acquired after the experiment snapshot even with early publication'):
        with database() as store:
            old = forecast(retrieved_at=CUTOFF-timedelta(minutes=1), value=10.)
            new = forecast(published_at=CUTOFF, retrieved_at=CAPTURE, value=20.)
            store.save([old, new])
            assert choose(store, snapshot=CAPTURE-timedelta(seconds=1))[0].observation == old
            selected = choose(store)[0]
            assert selected.observation == new
            assert selected.availability.rule == 'verified-publication'

    with it('preserves the original metadata and records the reconstructed decision'):
        with database() as store:
            row = forecast()
            store.save([row])
            assert choose(store) == []
            result = choose(store, policy='reconstructed')
            assert len(result) == 1 and result[0].observation == row
            decision = result[0].availability
            assert decision.reconstructed and decision.rule == 'esios-d1-schedule-and-update'
            assert decision.effective_at == local_at(PREVIOUS, time(11))
            assert not choose(store, policy='reconstructed', snapshot=CAPTURE-timedelta(seconds=1))

    with it('falls back to an earlier eligible forecast when the newest revision is too late'):
        with database() as store:
            early = forecast(retrieved_at=CAPTURE-timedelta(days=2), value=10.)
            updated = forecast(retrieved_at=CAPTURE-timedelta(days=1), value=20.,
                               source_updated_at=local_at(PREVIOUS, time(11, 30)))
            late = forecast(source_updated_at=CUTOFF+timedelta(seconds=1), value=30.)
            store.save([early, updated, late])
            assert choose(store, policy='reconstructed')[0].observation == updated
            assert choose(store, policy='reconstructed', clock=time(11, 15))[0].observation == early

    with it('uses the update timestamp to break ESIOS ties at the reconstructed schedule'):
        with database() as store:
            old = forecast(retrieved_at=CAPTURE-timedelta(days=1), value=10.,
                           source_updated_at=local_at(PREVIOUS, time(10, 55)))
            new = forecast(value=30., source_updated_at=local_at(PREVIOUS, time(10, 45)))
            store.save([old, new])
            assert choose(store, policy='reconstructed')[0].observation == old

    with it('prefers strict evidence over a later theoretical availability'):
        with database() as store:
            known = forecast(retrieved_at=local_at(PREVIOUS, time(10, 55)), value=10.)
            theoretical = forecast(value=20., source_updated_at=local_at(PREVIOUS, time(12)))
            store.save([known, theoretical])
            selected = choose(store, policy='reconstructed')[0]
            assert selected.observation == known and not selected.availability.reconstructed

    with it('does not replace a late explicit publication with a reconstruction'):
        with database() as store:
            store.save([forecast(published_at=CUTOFF+timedelta(seconds=1))])
            assert choose(store, policy='reconstructed') == []

    with it('prefers the earliest capture when gas revisions have the same theoretical availability'):
        with database() as store:
            start = local_at(DAY, time(6))
            end = local_at(DAY+timedelta(days=1), time(6))
            row = Observation('MIBGAS', 'pvb_d1_auction_price', 'ES', 'EUR/MWh',
                              start, end, 30., CAPTURE)
            older = replace(row, retrieved_at=CAPTURE-timedelta(days=1), value=20.)
            store.save([row, older])
            selected = choose(store, row=row, start=start, end=end, policy='reconstructed')[0]
            assert selected.observation == older
            assert selected.availability.rule == 'mibgas-session-auction-10'

    with it('never selects target-day or later OMIE prices as features even if already captured'):
        with database() as store:
            for zone in ('ES', 'PT'):
                row = Observation('OMIE', 'day_ahead_price', zone, 'EUR/MWh',
                                  START, START+timedelta(minutes=15), 42., CUTOFF)
                store.save([row])
                for policy in ('strict', 'reconstructed'):
                    rejects(lambda: choose(store, row=row, policy=policy))
                    rejects(lambda: choose(store, row=row, start=START+timedelta(days=2),
                                           end=END+timedelta(days=2), policy=policy))
                previous = replace(row, delivery_start=START-timedelta(minutes=15),
                                   delivery_end=START)
                store.save([previous])
                assert choose(store, row=previous, start=previous.delivery_start,
                              end=START)[0].observation == previous

    with it('preserves repeated local hours as distinct intervals and leaves gaps absent'):
        with database() as store:
            assert END-START == timedelta(hours=25)
            row = forecast(retrieved_at=CUTOFF)
            rows = [replace(row, delivery_start=START+timedelta(hours=i),
                            delivery_end=START+timedelta(hours=i+1)) for i in range(25) if i != 12]
            store.save(reversed(rows))
            selected = choose(store)
            assert [s.observation for s in selected] == rows
            assert len(selected) == 24
            repeated = [s.observation.delivery_start.astimezone(TZ) for s in selected[2:4]]
            assert [dt.hour for dt in repeated] == [2, 2]
            assert [dt.fold for dt in repeated] == [0, 1]

    with it('validates policy, cutoff, snapshot and delivery window on an empty store'):
        with database() as store:
            rejects(lambda: choose(store, policy='invalid'))
            rejects(lambda: choose(store, clock=time(12, 40)))
            rejects(lambda: choose(store, snapshot=CAPTURE.replace(tzinfo=None)))
            rejects(lambda: choose(store, start=START.replace(tzinfo=None)))
            rejects(lambda: choose(store, start=END, end=START))
            assert choose(store) == []
