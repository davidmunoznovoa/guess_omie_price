import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from mamba import description, it

from guess_omie_price.backtesting.engine import run_backtest
from guess_omie_price.backtesting.model import InputSample, ModelSpec, TrainingSample
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.dataset.availability import local_at
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore
from guess_omie_price.models.baselines import PERSISTENCE_SPEC, PersistenceModel

START = date(2025, 3, 26)
DAY = timedelta(days=1)
END = START + 7*DAY
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)
PLAN = build_split_plan(START, END, test_start=START+6*DAY,
                        train_days=2, validation_days=2)
FEATURE = 'omie_es_lag1'
MISSING = 'demand_forecast_d1'
SPEC = ModelSpec('synthetic', (FEATURE,))


def prices(day, value, *, revision=1, capture=None, modified=None, publication=None):
    if capture is None:
        capture = local_at(day, time.min)
    if modified is None:
        modified = datetime.combine(day-DAY, time(14)).isoformat()
    return [Observation(omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
                        start, end, value, capture, published_at=publication,
                        source_revision=revision, source_filename=f'marginalpdbc_{day:%Y%m%d}.{revision}',
                        source_catalog_modified_at=modified)
            for start, end in omie.delivery_intervals(day)]


@contextmanager
def database(*, policy='strict', missing_days=(), late_capture_days=()):
    with TemporaryDirectory() as directory:
        store = SQLiteStore(Path(directory)/'engine.sqlite3')
        store.initialize()
        for i in range(-1, 8):
            day = START+i*DAY
            if day not in missing_days:
                capture = SNAPSHOT-timedelta(seconds=1) if policy == 'reconstructed' or day in late_capture_days else None
                store.save(prices(day, float(i+10), capture=capture))
        yield store


def dataset(store, **kwargs):
    return build_daily_dataset(store, START, END,
                               **{'policy': 'strict', 'snapshot_at': SNAPSHOT, **kwargs})


class FakeModel:
    def __init__(self):
        self.fits = []
        self.predicted = []

    def fit(self, samples):
        assert isinstance(samples, tuple)
        assert all(isinstance(s, TrainingSample) for s in samples)
        self.fits.append(samples)

    def predict(self, sample):
        assert isinstance(sample, InputSample)
        assert not hasattr(sample, 'target_eur_mwh')
        assert not hasattr(sample, 'target')
        assert not hasattr(sample, 'store')
        assert len(self.fits) == 1
        self.predicted.append(sample)
        return sample.features[FEATURE]


def run(store, data=None, *, spec=SPEC, plan=PLAN, phase='validation', factory=FakeModel):
    return run_backtest(store, data if data is not None else dataset(store), plan, spec, factory, phase=phase)


def rejects(fn, message=''):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc), str(exc)
    else:
        raise AssertionError('Expected validation error')


with description('Chronological backtesting engine'):
    with it('fits a fresh model once per validation fold and exposes only declared immutable inputs'):
        with database() as store:
            models = []
            def factory():
                model = FakeModel()
                models.append(model)
                return model
            result = run(store, factory=factory)
            assert result['phase'] == 'validation' and len(result['folds']) == len(models) == 2
            assert [len(m.fits[0]) for m in models] == [2, 4]
            assert [len(m.predicted) for m in models] == [2, 2]
            for m, fold in zip(models, PLAN.validation, strict=True):
                assert all(s.inputs.day <= fold.train.end for s in m.fits[0])
                assert all(fold.evaluation.start <= s.day <= fold.evaluation.end for s in m.predicted)
                assert all(tuple(s.features) == (FEATURE,) for s in m.predicted)
                try:
                    m.predicted[0].features[FEATURE] = 100
                except TypeError:
                    pass
                else:
                    raise AssertionError('Expected immutable inputs')
            assert all(f['evaluation']['scorable_days'] == 2 for f in result['folds'])
            json.dumps(result, allow_nan=False)

    with it('does not use a revised retrospective target for training before that revision was known'):
        with database() as store:
            first = START
            capture = PLAN.validation[0].fit_cutoff + timedelta(seconds=1)
            store.save(prices(first, 99., revision=2, capture=capture,
                              modified=datetime.combine(capture.date(), time(14)).isoformat()))
            data = dataset(store)
            assert data.rows[0].target.value == 99.
            result = run(store, data)
            first_label = result['folds'][0]['training']['samples'][0]['label']
            later_label = result['folds'][1]['training']['samples'][0]['label']
            assert first_label['value'] == 10. and first_label['revisions'] == [1]
            assert later_label['value'] == 99. and later_label['revisions'] == [2]

    with it('applies the reconstructed label policy and excludes revisions modified after a fold cutoff'):
        with database(policy='reconstructed') as store:
            first = START
            late = PLAN.validation[0].evaluation.start
            store.save(prices(first, 99., revision=2, capture=SNAPSHOT,
                              modified=datetime.combine(late, time(14)).isoformat()))
            result = run(store, dataset(store, policy='reconstructed'))
            a = result['folds'][0]['training']['samples'][0]['label']
            b = result['folds'][1]['training']['samples'][0]['label']
            assert a['value'] == 10. and a['reconstructed_periods'] == 24
            # The next fold fits on the day after the modification, at 12:35.
            assert b['value'] == 99. and b['revisions'] == [2]
            assert b['reconstructed_periods'] == 24
            strict = run(store)
            assert all(f['status'] == 'insufficient_training_samples' for f in strict['folds'])

    with it('does not backdate an explicitly published revision or include a post-snapshot capture'):
        with database() as store:
            after = PLAN.validation[0].fit_cutoff + timedelta(seconds=1)
            store.save(prices(START, 90., revision=2, capture=after, publication=after))
            store.save(prices(START, 100., revision=3, capture=SNAPSHOT+DAY,
                              publication=local_at(START, time(1))))
            result = run(store, dataset(store, policy='reconstructed'))
            assert result['folds'][0]['training']['samples'][0]['label']['value'] == 10.
            assert result['folds'][1]['training']['samples'][0]['label']['value'] == 90.

    with it('uses validation outcomes eligible at the final fit cutoff, not later retrospective revisions'):
        with database() as store:
            day = PLAN.validation[0].evaluation.start
            capture = PLAN.test.fit_cutoff + timedelta(seconds=1)
            store.save(prices(day, 99., revision=2, capture=capture))
            data = dataset(store)
            assert data.rows[(day-START).days].target.value == 99.
            result = run(store, data)
            p = result['folds'][0]['evaluation']['predictions'][0]
            assert result['evaluation_label_basis'] == 'final_fit_cutoff'
            assert p['actual_eur_mwh'] == 12. and p['label']['revisions'] == [1]
            assert p['label']['cutoff'] == PLAN.test.fit_cutoff.isoformat()

    with it('requires explicit test phase and scores against the frozen retrospective outcome'):
        with database() as store:
            day = PLAN.test.evaluation.start
            store.save(prices(day, 99., revision=2, capture=SNAPSHOT))
            result = run(store, phase='test')
            assert len(result['folds']) == 1 and result['phase'] == 'test'
            fold = result['folds'][0]
            assert fold['fold']['role'] == 'test' and fold['training']['used_days'] == 6
            assert result['evaluation_label_basis'] == 'snapshot'
            assert fold['evaluation']['predictions'][0]['actual_eur_mwh'] == 99.
            assert all(s['date'] < day.isoformat() for s in fold['training']['samples'])
            assert fold['training']['samples'][4]['label']['expected_periods'] == 23
            rejects(lambda: run(store, phase='all'), 'Unsupported backtest phase')

    with it('predicts without a known evaluation outcome and reports unscorable dates separately'):
        day = PLAN.validation[0].evaluation.start
        with database(missing_days=(day,)) as store:
            result = run(store)
            f = result['folds'][0]['evaluation']
            assert f['predicted_days'] == 1 and f['unscorable_days'] == 1
            assert f['predictions'][0]['actual_eur_mwh'] is None
            assert f['predictions'][0]['prediction_eur_mwh'] == 11.
            assert f['excluded_days'] == 1 and f['excluded'][0]['reason'] == 'missing_features'

    with it('rejects partial training labels without using a retrospective complete label'):
        with database(missing_days=(START,)) as store:
            observations = prices(START, 40.)
            store.save(observations[:-1])
            store.save([replace(observations[-1], retrieved_at=SNAPSHOT)])
            data = dataset(store)
            assert data.rows[0].target.value == 40.
            result = run(store, data)
            train = result['folds'][0]['training']
            assert train['used_days'] == 0  # second row lacks its complete lag1 at its own cutoff
            assert train['excluded'][0]['reason'] == 'training_label_unavailable'
            assert train['excluded'][0]['label']['periods'] == 23
            assert train['excluded'][1]['reason'] == 'missing_features'

    with it('makes missing-input requirements model-specific and never imputes automatically'):
        with database() as store:
            strict_spec = ModelSpec('requires-demand', (FEATURE, MISSING))
            result = run(store, spec=strict_spec)
            assert all(f['training']['used_days'] == 0 for f in result['folds'])
            class MissingModel(FakeModel):
                def predict(self, sample):
                    assert sample.features[MISSING] is None
                    return super().predict(sample)
            optional = ModelSpec('allows-demand', (FEATURE, MISSING), allow_missing=(MISSING,))
            result = run(store, spec=optional, factory=MissingModel)
            assert all(f['evaluation']['predicted_days'] == 2 for f in result['folds'])

    with it('skips insufficient training folds without fitting or predicting'):
        with database() as store:
            def never():
                raise AssertionError('Factory must not be called')
            spec = ModelSpec('insufficient', (FEATURE,), min_train_samples=100)
            result = run(store, spec=spec, factory=never)
            assert all(f['status'] == 'insufficient_training_samples' for f in result['folds'])
            assert all(f['evaluation']['excluded_days'] == f['evaluation']['nominal_days'] for f in result['folds'])
            assert all(r['reason'] == 'insufficient_training_samples' for f in result['folds']
                       for r in f['evaluation']['excluded'])

    with it('rejects malformed configuration, unknown features and dataset or plan misalignment'):
        rejects(lambda: ModelSpec('', (FEATURE,)))
        rejects(lambda: ModelSpec('bad', (FEATURE, FEATURE)))
        rejects(lambda: ModelSpec('bad', (FEATURE,), allow_missing=('unknown',)))
        rejects(lambda: ModelSpec('bad', (FEATURE,), min_train_samples=0))
        with database() as store:
            data = dataset(store)
            rejects(lambda: run(store, data, spec=ModelSpec('bad', ('target_eur_mwh',))), 'catalog')
            rejects(lambda: run(store, replace(data, rows=data.rows[1:])), 'ordered row')
            rejects(lambda: run(store, replace(data, clock=time(12))), 'range and cutoff')
            fold = replace(PLAN.validation[0], fit_cutoff=PLAN.validation[0].fit_cutoff+DAY)
            rejects(lambda: run(store, data, plan=replace(PLAN, validation=(fold, *PLAN.validation[1:]))), 'chronological')

    with it('rejects input evidence after the row cutoff even when the fold fits later'):
        with database() as store:
            data = dataset(store)
            row = data.rows[0]
            feature = row.features[FEATURE]
            first = feature.selected[0]
            late = replace(first, availability=replace(first.availability, effective_at=row.cutoff+DAY))
            bad_feature = replace(feature, selected=(late, *feature.selected[1:]))
            row = replace(row, features={**row.features, FEATURE: bad_feature})
            rejects(lambda: run(store, replace(data, rows=(row, *data.rows[1:]))), 'Ineligible input evidence')

    with it('rejects reuse of the same model instance and invalid predictions'):
        with database() as store:
            model = FakeModel()
            rejects(lambda: run(store, factory=lambda: model), 'reused an instance')
            for bad in (float('nan'), float('inf'), '12', True):
                class BadModel(FakeModel):
                    def predict(self, sample):
                        return bad
                rejects(lambda: run(store, factory=BadModel), 'non-finite or non-numeric')

    with it('preserves gap days and sliding windows when forming training samples'):
        with database() as store:
            plan = build_split_plan(START, END, test_start=START+6*DAY, train_days=2,
                                    validation_days=1, gap_days=1, strategy='sliding')
            result = run(store, plan=plan)
            for fold, outcome in zip(plan.validation, result['folds'], strict=True):
                dates = [s['date'] for s in outcome['training']['samples']]
                assert dates == [fold.train.start.isoformat(), fold.train.end.isoformat()]
                assert fold.gap.start.isoformat() not in dates

    with it('evaluates the persistence baseline through the real model contract'):
        with database() as store:
            result = run(
                store,
                spec=PERSISTENCE_SPEC,
                factory=PersistenceModel,
            )

            predictions = [
                p
                for fold in result['folds']
                for p in fold['evaluation']['predictions']
            ]

            assert result['phase'] == 'validation'
            assert len(predictions) == 4

            assert [
                p['prediction_eur_mwh']
                for p in predictions
            ] == [11., 12., 13., 14.]

            assert [
                p['actual_eur_mwh']
                for p in predictions
            ] == [12., 13., 14., 15.]

            assert all(
                fold['status'] == 'fitted'
                for fold in result['folds']
            )
