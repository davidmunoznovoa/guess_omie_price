"""Small model contract: inputs only at predict time, labels only at fit time."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    features: tuple[str, ...]
    allow_missing: tuple[str, ...] = ()
    min_train_samples: int = 1

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError('Model name cannot be empty')
        for field in ('features', 'allow_missing'):
            value = getattr(self, field)
            if not isinstance(value, tuple) or any(not isinstance(n, str) or not n.strip() for n in value):
                raise ValueError(f'{field} must be a tuple of feature names')
            if len(set(value)) != len(value):
                raise ValueError(f'{field} cannot contain duplicates')
        if not self.features or not set(self.allow_missing) <= set(self.features):
            raise ValueError('Specify features and allow missing only for declared features')
        if type(self.min_train_samples) is not int or self.min_train_samples < 1:
            raise ValueError('min_train_samples must be a positive integer')


@dataclass(frozen=True, slots=True)
class InputSample:
    day: date
    features: Mapping[str, float | None]


@dataclass(frozen=True, slots=True)
class TrainingSample:
    inputs: InputSample
    target_eur_mwh: float


class ForecastModel(Protocol):
    """A factory must return a fresh model; fit learns, predict must not refit.

    All learned preprocessing belongs inside fit. The model must not obtain
    additional data from external sources or use evaluation labels.
    """
    def fit(self, samples: tuple[TrainingSample, ...]) -> None: ...

    def predict(self, sample: InputSample) -> float: ...
