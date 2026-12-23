"""An observation describes one delivery interval and one version of a value."""
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware datetime required")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class Observation:
    source: str
    indicator: str
    zone: str
    unit: str
    delivery_start: datetime
    delivery_end: datetime
    value: float
    retrieved_at: datetime
    published_at: datetime | None = None
    source_updated_at: datetime | None = None
    source_revision: int | None = None
    source_filename: str | None = None
    source_catalog_modified_at: str | None = None

    def __post_init__(self):
        for field in ("source", "indicator", "zone", "unit"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} cannot be empty")
        for field in ("delivery_start", "delivery_end", "retrieved_at", "published_at", "source_updated_at"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, as_utc(value))
        if self.delivery_end <= self.delivery_start:
            raise ValueError("Delivery interval must be positive")
        if self.published_at is not None and self.published_at > self.retrieved_at:
            raise ValueError("Publication cannot follow retrieval")
        if self.source_revision is not None and (type(self.source_revision) is not int or self.source_revision < 1):
            raise ValueError("Source revision must be a positive integer")
        if self.source_revision is not None and not self.source_filename:
            raise ValueError("Source revision requires a filename")
        if not isfinite(self.value):
            raise ValueError("Observation value must be finite")

    @property
    def available_at(self) -> datetime:
        # A supplied publication must refer to this exact version of the value.
        return self.published_at or self.retrieved_at


class DataSource(ABC):
    @abstractmethod
    def fetch(self, start: date, end: date) -> Iterable[Observation]:
        """Fetch delivery dates inclusive; raise on acquisition failure."""
