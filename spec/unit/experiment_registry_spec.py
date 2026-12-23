import json
from contextlib import contextmanager, redirect_stdout
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.backtesting.engine import run_backtest
from guess_omie_price.backtesting.fingerprints import fingerprint
from guess_omie_price.backtesting.model import ModelSpec
from guess_omie_price.backtesting.registry import ExperimentRegistry, run_experiment
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.cli import main
from guess_omie_price.dataset.availability import local_at
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

START = date(2025, 3, 26)
DAY = timedelta(days=1)
END = START + 7 * DAY
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)
PLAN = build_split_plan(START, END, test_start=START+6*DAY, train_days=2, validation_days=2)
FEATURE = 'omie_es_lag1'
SPEC = ModelSpec('synthetic', (FEATURE,))


def prices(day, value, *, revision=1, capture=None):
    capture = capture if capture is not None else local_at(day, time.min)
    return [Observation(omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
                        start, end, value, capture, source_revision=revision,
                        source_filename=f'marginalpdbc_{day:%Y%m%d}.{revision}',
                        source_catalog_modified_at=datetime.combine(day-DAY, time(14)).isoformat())
            for start, end in omie.delivery_intervals(day)]


@contextmanager
def setup():
    with TemporaryDirectory() as directory:
        store = SQLiteStore(Path(directory) / 'source.sqlite3')
        store.initialize()
        for i in range(-1, 8):
            store.save(prices(START+i*DAY, float(10+i)))
        registry = ExperimentRegistry(Path(directory) / 'experiments')
        yield store, registry


def data(store, **kwargs):
    return build_daily_dataset(store, START, END,
                               **{'policy': 'strict', 'snapshot_at': SNAPSHOT, **kwargs})


class FakeModel:
    def fit(self, samples):
        pass

    def predict(self, sample):
        return sample.features[FEATURE]


def run(store, registry, *, dataset=None, factory=FakeModel, **kwargs):
    return run_experiment(store, dataset if dataset is not None else data(store), PLAN, SPEC,
                          factory, registry=registry, **{
                              'model_version': 'synthetic-v1', 'parameters': {'alpha': 1, 'nested': [True, None]},
                              'code_revision': 'a'*40, 'code_dirty': False, 'random_seed': 42,
                              'extra_packages': ('nonexistent-guess-omie-test-distribution',), **kwargs})


def rejects(fn, error=ValueError):
    try:
        fn()
    except error:
        return
    raise AssertionError(f'Expected {error.__name__}')


with description('Experiment registry and provenance'):
    with it('round-trips an engine run including environment, configuration and source fingerprints'):
        with setup() as (store, registry):
            artifact = run(store, registry)
            payload = artifact['payload']
            result = payload['result']
            assert artifact['experiment_id'] == fingerprint(payload)
            assert registry.get(artifact['experiment_id']) == artifact
            assert payload['registry_version'] == '1' and result['engine_version'] == '2'
            assert result['phase'] == 'validation' and len(result['folds']) == 2
            assert result['input_fingerprint']['days'] == 6
            assert len(result['input_fingerprint']['sha256']) == 64
            assert len(result['folds'][0]['training']['samples'][0]['label']['evidence_sha256']) == 64
            assert len(result['folds'][0]['evaluation']['predictions'][0]['label']['evidence_sha256']) == 64
            assert payload['provenance']['random_seed'] == 42
            assert payload['provenance']['environment']['packages']['nonexistent-guess-omie-test-distribution'] is None
            assert len(payload['configuration_sha256']) == 64

    with it('deduplicates identical content without replacing the initial artifact'):
        with setup() as (store, registry):
            first = run(store, registry)
            second = run(store, registry, parameters={'nested': [True, None], 'alpha': 1})
            assert first == second
            assert len(list(registry.directory.glob('*.json'))) == 1
            assert not list(registry.directory.glob('*.tmp'))

    with it('separates configurations and differing outcomes under one configuration'):
        with setup() as (store, registry):
            first = run(store, registry)
            changed = run(store, registry, random_seed=43)
            assert first['experiment_id'] != changed['experiment_id']
            assert first['payload']['configuration_sha256'] != changed['payload']['configuration_sha256']
            class Alternative(FakeModel):
                def predict(self, sample):
                    return super().predict(sample) + 1
            outcome = run(store, registry, factory=Alternative)
            assert first['experiment_id'] != outcome['experiment_id']
            assert first['payload']['configuration_sha256'] == outcome['payload']['configuration_sha256']

    with it('keeps test outcomes out of validation fingerprints and identities'):
        with setup() as (store, registry):
            original = run(store, registry)
            day = PLAN.test.evaluation.start
            store.save(prices(day, 900., revision=2, capture=SNAPSHOT))
            changed = run(store, registry)
            assert original == changed
            final = run(store, registry, phase='test')
            assert final['payload']['result']['folds'][0]['evaluation']['predictions'][0]['actual_eur_mwh'] == 900.
            assert final['experiment_id'] != original['experiment_id']

    with it('fingerprints changed source evidence even when selected numerical values are unchanged'):
        with setup() as (store, registry):
            original = run(store, registry)
            day = START-DAY
            store.save(prices(day, 9., revision=2, capture=local_at(day, time(1))))
            changed = run(store, registry)
            a, b = original['payload']['result'], changed['payload']['result']
            assert a['input_fingerprint']['sha256'] != b['input_fingerprint']['sha256']
            assert a['folds'] == b['folds']
            assert original['experiment_id'] != changed['experiment_id']

    with it('fingerprints revised training evidence even when the daily mean is unchanged'):
        with setup() as (store, registry):
            before = run(store, registry)['payload']['result']['folds'][0]['training']['samples'][0]['label']
            store.save(prices(START, 10., revision=2, capture=local_at(START, time(1))))
            after = run(store, registry)['payload']['result']['folds'][0]['training']['samples'][0]['label']
            assert before['value'] == after['value']
            assert before['evidence_sha256'] != after['evidence_sha256']

    with it('lists summaries without accessing SQLite and filters phases'):
        with setup() as (store, registry):
            assert registry.list() == []
            validation = run(store, registry)
            final = run(store, registry, phase='test')
            assert {r['experiment_id'] for r in registry.list()} == {validation['experiment_id'], final['experiment_id']}
            assert registry.list(phase='validation')[0]['predicted_days'] == 4
            assert registry.list(phase='test')[0]['scorable_days'] == 2
            rejects(lambda: registry.list(phase='all'))

    with it('detects changed payloads and refuses malformed identifiers and missing runs'):
        with setup() as (store, registry):
            artifact = run(store, registry)
            identity = artifact['experiment_id']
            path = registry.directory / f'{identity}.json'
            artifact['payload']['result']['phase'] = 'test'
            path.write_text(json.dumps(artifact), encoding='utf-8')
            rejects(lambda: registry.get(identity))
            rejects(lambda: registry.list())
            rejects(lambda: registry.get('../source.sqlite3'))
            rejects(lambda: registry.get('0'*64), FileNotFoundError)

    with it('rejects invalid provenance before fitting and leaves no partial record on model failure'):
        with setup() as (store, registry):
            def never():
                raise AssertionError('Factory must not be called for invalid provenance')
            for bad in ({'parameters': {'x': float('nan')}}, {'parameters': {1: 'bad'}},
                        {'parameters': {'x': object()}}, {'random_seed': True},
                        {'code_revision': ''}, {'code_dirty': None}):
                rejects(lambda: run(store, registry, factory=never, **bad))
            class Broken(FakeModel):
                def predict(self, sample):
                    raise RuntimeError('failed')
            rejects(lambda: run(store, registry, factory=Broken), RuntimeError)
            assert registry.list() == [] and not registry.directory.exists()

    with it('cleans temporary files if atomic publication fails'):
        with setup() as (store, registry):
            with patch('guess_omie_price.backtesting.registry.os.link', side_effect=OSError('failure')):
                rejects(lambda: run(store, registry), OSError)
            assert list(registry.directory.iterdir()) == []

    with it('exposes list and show through CLI without an existing data database'):
        with setup() as (store, registry):
            artifact = run(store, registry)
            prefix = ['--db', str(registry.directory/'nonexistent.sqlite3'),
                      'experiments', '--directory', str(registry.directory)]
            stdout = StringIO()
            with redirect_stdout(stdout):
                assert main(prefix+['list', '--phase', 'validation']) == 0
            assert json.loads(stdout.getvalue())[0]['experiment_id'] == artifact['experiment_id']
            stdout = StringIO()
            with redirect_stdout(stdout):
                assert main(prefix+['show', artifact['experiment_id']]) == 0
            assert json.loads(stdout.getvalue()) == artifact
            assert not (registry.directory/'nonexistent.sqlite3').exists()

    with it('records an empty-insufficient fold without calling the model and does not invent metrics'):
        with setup() as (store, registry):
            def never():
                raise AssertionError('Factory must not be called')
            spec = ModelSpec('insufficient', (FEATURE,), min_train_samples=100)
            artifact = run_experiment(store, data(store), PLAN, spec, never, registry=registry,
                                      model_version='1', parameters={}, code_revision='local', code_dirty=True)
            result = artifact['payload']['result']
            assert all(f['status'] == 'insufficient_training_samples' for f in result['folds'])
            assert registry.list()[0]['predicted_days'] == 0
            assert 'metrics' not in result

    with it('keeps complete experiment identity compatible with the legacy input fingerprint'):
        from dataclasses import asdict

        def legacy(row, names):
            return fingerprint({'date': row.day, 'cutoff': row.cutoff,
                                'features': {name: asdict(row.features[name]) for name in names}})

        with setup() as (store, registry):
            dataset = data(store, include_market=True, include_energy=True)
            names = tuple(item.name for item in dataset.catalog)
            spec = ModelSpec('wide', names, allow_missing=tuple(name for name in names if name != FEATURE))
            for phase in ('validation', 'test'):
                def execute():
                    return run_experiment(store, dataset, PLAN, spec, FakeModel, registry=registry,
                                          model_version='1', parameters={}, code_revision='local',
                                          code_dirty=False, phase=phase)
                with patch('guess_omie_price.backtesting.engine.input_row_fingerprint', legacy):
                    reference = execute()
                assert execute() == reference
            assert len(registry.list()) == 2
