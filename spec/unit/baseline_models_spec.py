from datetime import date

from mamba import description, it

from guess_omie_price.backtesting.model import (
    InputSample,
    TrainingSample,
)
from guess_omie_price.models.baselines import (
    PERSISTENCE_MODEL_VERSION,
    PERSISTENCE_SPEC,
    PersistenceModel,
)


DAY = date(2025, 1, 15)
FEATURE = 'omie_es_lag1'


def sample(value):
    return InputSample(DAY, {FEATURE: value})


with description('Persistence baseline'):
    with it('declares only the required previous-day OMIE ES price'):
        assert PERSISTENCE_SPEC.name == 'persistence_d1'
        assert PERSISTENCE_SPEC.features == (FEATURE,)
        assert PERSISTENCE_SPEC.allow_missing == ()
        assert PERSISTENCE_SPEC.min_train_samples == 1
        assert PERSISTENCE_MODEL_VERSION == '1'

    with it('predicts the previous-day electricity price'):
        model = PersistenceModel()
        model.fit(())
        assert model.predict(sample(85.25)) == 85.25

    with it('preserves zero and negative electricity prices'):
        model = PersistenceModel()
        model.fit(())

        for value in (0., -0.5, -12.75):
            assert model.predict(sample(value)) == value

    with it('does not learn from training samples or labels'):
        model = PersistenceModel()

        model.fit((
            TrainingSample(sample(20.), 100.),
            TrainingSample(sample(40.), 200.),
        ))

        assert model.predict(sample(65.)) == 65.

        model.fit((
            TrainingSample(sample(30.), -100.),
        ))

        assert model.predict(sample(65.)) == 65.

    with it('rejects missing inputs without imputing a price'):
        model = PersistenceModel()
        model.fit(())

        for inputs in (sample(None), InputSample(DAY, {})):
            try:
                model.predict(inputs)
            except ValueError as exc:
                assert FEATURE in str(exc)
            else:
                raise AssertionError('Expected missing-input error')
