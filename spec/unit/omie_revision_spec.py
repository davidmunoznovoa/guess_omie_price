from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from mamba import description, it

from guess_omie_price.dataset.availability import assess_availability, local_at, prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.dataset.selection import select_feature_versions
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SCHEMA, SQLiteStore

DAY = date(2023, 5, 28)
CAPTURE = datetime(2026, 12, 23, tzinfo=UTC)
START, END = omie.delivery_intervals(DAY)[0][0], omie.delivery_intervals(DAY)[-1][1]
NEXT_DAY = DAY + timedelta(days=1)
CUTOFF = prediction_cutoff(NEXT_DAY)


def rows(revision=None, modified=None, capture=CAPTURE, value=42):
    return [Observation('OMIE', 'day_ahead_price', 'ES', 'EUR/MWh', start, end, value, capture,
                        source_revision=revision, source_filename=f'marginalpdbc_{DAY:%Y%m%d}.{revision}' if revision else None,
                        source_catalog_modified_at=modified)
            for start, end in omie.delivery_intervals(DAY)]


def select(store, policy='reconstructed', snapshot=CAPTURE):
    return select_feature_versions(store, 'OMIE', 'day_ahead_price', 'ES', 'EUR/MWh',
                                   delivery_day=NEXT_DAY, delivery_from=START, delivery_to=END,
                                   snapshot_at=snapshot, policy=policy)


with description('Revision-aware temporal selection'):
    with it('migrates schema two without inventing legacy source metadata'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            old = rows()[0]
            with store.connect() as db:
                db.executescript(SCHEMA + '\nALTER TABLE observations ADD COLUMN source_updated_at TEXT;\nPRAGMA user_version=2;')
                db.execute('INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                           (old.source, old.indicator, old.zone, old.unit,
                            old.delivery_start.isoformat(timespec='microseconds'), old.delivery_end.isoformat(timespec='microseconds'),
                            old.value, CAPTURE.isoformat(timespec='microseconds'), None,
                            CAPTURE.isoformat(timespec='microseconds'), None))
            store.initialize()
            store.initialize()
            with store.connect() as db:
                assert db.execute('PRAGMA user_version').fetchone()[0] == 3
            assert store.as_of('OMIE', 'day_ahead_price', 'ES', CAPTURE) == [old]

    with it('uses modification only in a clearly reconstructed conservative rule'):
        first = rows(1, '2023-05-27T13:30:00')[0]
        late = rows(2, '2023-05-28T15:00:00')[0]
        assert assess_availability(first, CUTOFF, 'strict') is None
        result = assess_availability(first, CUTOFF, 'reconstructed')
        assert result.reconstructed and result.effective_at == local_at(DAY, time.min)
        assert assess_availability(late, CUTOFF, 'reconstructed') is None
        assert assess_availability(replace(first, source_catalog_modified_at=None), CUTOFF, 'reconstructed') is None

    with it('keeps the previous eligible revision as feature and the highest captured revision as target'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(rows(2, '2023-05-28T15:00:00', CAPTURE-timedelta(hours=1), 99))
            store.save(rows(1, '2023-05-27T13:30:00'))
            assert {s.observation.source_revision for s in select(store)} == {1}
            assert not select(store, 'strict')
            target = build_daily_dataset(store, DAY, DAY, snapshot_at=CAPTURE).rows[0].target
            assert target.value == 99 and {r.source_revision for r in target.observations} == {2}

    with it('does not use an untagged retrospective capture to bypass a late revision'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(rows(capture=CAPTURE-timedelta(hours=1)))
            store.save(rows(2, '2023-05-28T15:00:00', value=99))
            assert not select(store)
            assert select(store, snapshot=CAPTURE-timedelta(seconds=1))
            store.save(rows(capture=CUTOFF-timedelta(minutes=1), value=11))
            assert {s.observation.value for s in select(store)} == {11}

    with it('prefers the highest eligible numeric revision regardless of capture order'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            store.save(rows(10, '2023-05-27T15:00:00', CAPTURE-timedelta(hours=1), 99))
            store.save(rows(2, '2023-05-27T14:00:00'))
            assert {s.observation.source_revision for s in select(store)} == {10}
