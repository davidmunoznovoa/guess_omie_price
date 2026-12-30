"""Deterministic reference models for day-ahead price forecasting."""

from guess_omie_price.backtesting.model import (
    InputSample,
    ModelSpec,
    TrainingSample,
)


PERSISTENCE_MODEL_VERSION = '1'

PERSISTENCE_SPEC = ModelSpec(
    name='persistence_d1',
    features=('omie_es_lag1',),
)


class PersistenceModel:
    """Predict the daily price using the eligible previous-day price."""

    def fit(self, samples: tuple[TrainingSample, ...]) -> None:
        """Persistence has no trainable parameters."""
        pass

    def predict(self, sample: InputSample) -> float:
        value = sample.features.get('omie_es_lag1')

        if value is None:
            raise ValueError('Persistence requires omie_es_lag1')

        return value
