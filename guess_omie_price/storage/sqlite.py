"""SQLite storage with explicit observation versions and as-of queries."""
import sqlite3
from collections.abc import Iterable
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from guess_omie_price.sources.base import Observation, as_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    source TEXT NOT NULL, indicator TEXT NOT NULL, zone TEXT NOT NULL,
    unit TEXT NOT NULL, delivery_start TEXT NOT NULL, delivery_end TEXT NOT NULL,
    value REAL NOT NULL, retrieved_at TEXT NOT NULL, published_at TEXT,
    available_at TEXT NOT NULL,
    PRIMARY KEY (source, indicator, zone, unit, delivery_start, delivery_end, available_at)
);
CREATE INDEX IF NOT EXISTS observations_as_of
ON observations(source, indicator, zone, available_at, delivery_start);
"""


def stamp(value):
    return as_utc(value).isoformat(timespec="microseconds") if value is not None else None


class SQLiteStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3):
                raise RuntimeError(f"Unsupported schema version: {version}")
            if version < 3:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    for statement in SCHEMA.split(";"):
                        if statement.strip():
                            db.execute(statement)
                    version = 1
                if version == 1:
                    db.execute("ALTER TABLE observations ADD COLUMN source_updated_at TEXT")
                    version = 2
                if version == 2:
                    db.execute("ALTER TABLE observations ADD COLUMN source_revision INTEGER")
                    db.execute("ALTER TABLE observations ADD COLUMN source_filename TEXT")
                    db.execute("ALTER TABLE observations ADD COLUMN source_catalog_modified_at TEXT")
                    db.execute("PRAGMA user_version=3")

    def save(self, observations: Iterable[Observation]) -> int:
        """Atomic batch; exact replays are idempotent, conflicting versions fail."""
        count = 0
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for obs in observations:
                key = (obs.source, obs.indicator, obs.zone, obs.unit,
                       stamp(obs.delivery_start), stamp(obs.delivery_end))
                available = stamp(obs.available_at)
                published = stamp(obs.published_at)
                existing = db.execute("""
                    SELECT value, published_at, source_updated_at, source_revision, source_filename,
                           source_catalog_modified_at FROM observations WHERE
                    (source, indicator, zone, unit, delivery_start, delivery_end, available_at)
                    = (?, ?, ?, ?, ?, ?, ?)
                """, (*key, available)).fetchone()
                if existing is not None:
                    if tuple(existing) != (obs.value, published, stamp(obs.source_updated_at),
                                           obs.source_revision, obs.source_filename, obs.source_catalog_modified_at):
                        raise ValueError("Conflicting observation version")
                    # Keep earliest retrieval for the same published version.
                    db.execute("""UPDATE observations SET retrieved_at=min(retrieved_at, ?)
                        WHERE (source, indicator, zone, unit, delivery_start, delivery_end, available_at)
                        = (?, ?, ?, ?, ?, ?, ?)""", (stamp(obs.retrieved_at), *key, available))
                    continue
                db.execute("INSERT INTO observations (source, indicator, zone, unit, delivery_start, delivery_end, value, retrieved_at, published_at, available_at, source_updated_at, source_revision, source_filename, source_catalog_modified_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (*key, obs.value, stamp(obs.retrieved_at), published, available, stamp(obs.source_updated_at), obs.source_revision,
                            obs.source_filename, obs.source_catalog_modified_at))
                count += 1
        return count

    def as_of(self, source, indicator, zone, cutoff: datetime, *,
              delivery_from: datetime | None = None,
              delivery_to: datetime | None = None) -> list[Observation]:
        """Latest available version per delivery interval and unit at cutoff."""
        filters = ["source=?", "indicator=?", "zone=?", "available_at<=?"]
        params = [source, indicator, zone, stamp(cutoff)]
        if delivery_from is not None:
            filters.append("delivery_start>=?")
            params.append(stamp(delivery_from))
        if delivery_to is not None:
            filters.append("delivery_end<=?")
            params.append(stamp(delivery_to))
        where = " AND ".join(filters)
        with self.connect() as db:
            rows = db.execute(f"""
                SELECT * FROM (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY unit, delivery_start, delivery_end
                        ORDER BY COALESCE(source_revision, 0) DESC, available_at DESC
                    ) AS rank FROM observations
                    WHERE {where}
                ) WHERE rank=1 ORDER BY delivery_start, delivery_end, unit
            """, params).fetchall()
        return [self._observation(row) for row in rows]

    def versions(self, source, indicator, zone, unit, *,
                 delivery_from: datetime, delivery_to: datetime,
                 snapshot_at: datetime) -> list[Observation]:
        """All versions fully inside a delivery window and captured by snapshot.

        No availability cutoff or ranking is applied: callers can assess
        reconstructed availability without losing earlier eligible versions.
        """
        start, end = stamp(delivery_from), stamp(delivery_to)
        snapshot = stamp(snapshot_at)
        if start >= end:
            raise ValueError("Delivery window must be positive")
        with self.connect() as db:
            rows = db.execute("""
                SELECT * FROM observations
                WHERE source=? AND indicator=? AND zone=? AND unit=?
                  AND delivery_start>=? AND delivery_end<=?
                  AND retrieved_at<=?
                ORDER BY delivery_start, delivery_end, available_at
            """, (source, indicator, zone, unit, start, end, snapshot)).fetchall()
        return [self._observation(row) for row in rows]

    @staticmethod
    def _observation(r):
        return Observation(source=r["source"], indicator=r["indicator"], zone=r["zone"],
                           unit=r["unit"], delivery_start=datetime.fromisoformat(r["delivery_start"]),
                           delivery_end=datetime.fromisoformat(r["delivery_end"]), value=r["value"],
                           retrieved_at=datetime.fromisoformat(r["retrieved_at"]),
                           published_at=datetime.fromisoformat(r["published_at"]) if r["published_at"] else None,
                           source_updated_at=datetime.fromisoformat(r["source_updated_at"]) if r["source_updated_at"] else None,
                           source_revision=r["source_revision"], source_filename=r["source_filename"],
                           source_catalog_modified_at=r["source_catalog_modified_at"])

    def status(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT source, indicator, zone, unit, COUNT(*) AS versions,
                    MIN(delivery_start) AS first_delivery, MAX(delivery_end) AS end_exclusive
                FROM observations GROUP BY source, indicator, zone, unit
                ORDER BY source, indicator, zone, unit
            """)]
