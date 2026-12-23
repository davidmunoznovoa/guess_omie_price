#!/usr/bin/env python3
"""PR #4 / 2.8.3: offline integral diagnostic; not a forecasting benchmark.
Run from the project's virtualenv and repository root. No network or source writes.
"""
import argparse
import gc
import hashlib
import json
import os
import resource
import sqlite3
import subprocess
import sys
from contextlib import closing, redirect_stdout
from datetime import UTC, date, datetime, time
from io import StringIO
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import guess_omie_price
from guess_omie_price.backtesting.metrics import calculate_metrics, compare_results
from guess_omie_price.backtesting.model import InputSample, ModelSpec, TrainingSample
from guess_omie_price.backtesting.registry import ExperimentRegistry, run_experiment
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.cli import main as project_cli
from guess_omie_price.dataset.availability import POLICIES, prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.storage.sqlite import SQLiteStore

RESERVED_TEST = date(2026, 1, 1)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def peak_mib():
    # Linux reports KiB; macOS reports bytes. Only these platforms are supported.
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(raw / (1024 if sys.platform.startswith('linux') else 1024**2), 2)


class Timings:
    def __init__(self):
        self.entries = {}

    def run(self, name, fn):
        print(f'[{name}] starting', file=sys.stderr, flush=True)
        start = perf_counter()
        result = fn()
        entry = {'elapsed_seconds': round(perf_counter() - start, 3),
                 'process_peak_rss_mib': peak_mib()}
        self.entries[name] = entry
        print(f'[{name}] {entry}', file=sys.stderr, flush=True)
        return result


def provenance():
    # The editable installation must resolve to the source tree being identified.
    package = Path(guess_omie_price.__file__).resolve().parent
    root = Path(subprocess.check_output(
        ['git', '-C', str(package), 'rev-parse', '--show-toplevel'], text=True).strip())
    revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    dirty = bool(subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain'], text=True).strip())
    return {'code_revision': revision, 'code_dirty': dirty,
            'script_sha256': sha_file(Path(__file__).resolve())}


def freeze_database(path, copy):
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as source:
        with closing(sqlite3.connect(copy)) as dest:
            source.backup(dest, pages=512, sleep=0.1)
    snapshot = datetime.now(UTC)
    with closing(sqlite3.connect(copy)) as db:
        require(db.execute('PRAGMA user_version').fetchone()[0] == 3, 'Expected SQLite schema 3')
        require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity check failed')
    return snapshot


def dataset_summary(data):
    require(len(data.catalog) == 105, 'Expected 105 input features')
    require(len(data.rows) == (data.end - data.start).days + 1, 'Missing daily rows')
    summary = data.summary()
    columns = []
    for spec in data.catalog:
        present = sum(row.features[spec.name].value is not None for row in data.rows)
        reconstructed = sum(row.features[spec.name].value is not None and
                            row.features[spec.name].quality.reconstructed > 0 for row in data.rows)
        require(summary['missing_by_feature'][spec.name] == len(data.rows) - present,
                f'Inconsistent coverage for {spec.name}')
        columns.append({'feature': spec.name, 'source': spec.source, 'required': spec.required,
                        'present_days': present, 'missing_days': len(data.rows) - present,
                        'coverage_pct': round(100 * present / len(data.rows), 2),
                        'reconstructed_days': reconstructed})
    return {'dataset_version': data.to_dict(summary_only=True)['dataset_version'],
            'feature_count': len(columns), 'summary': summary,
            'calendar_metadata': data.calendar_metadata, 'features': columns}


class ConstantProbe:
    """Exercise the interface; no model selection and no predictive claims."""
    def __init__(self, value, features):
        self.value = value
        self.features = features
        self.fitted = False

    def check_inputs(self, inputs):
        require(isinstance(inputs, InputSample), 'Unexpected input type')
        require(tuple(inputs.features) == self.features, 'Unexpected input columns or order')
        require(not hasattr(inputs, 'target_eur_mwh'), 'Target exposed to prediction input')

    def fit(self, samples):
        require(not self.fitted and isinstance(samples, tuple) and samples, 'Invalid fit invocation')
        for sample in samples:
            require(isinstance(sample, TrainingSample), 'Unexpected training sample type')
            self.check_inputs(sample.inputs)
        self.fitted = True

    def predict(self, sample):
        require(self.fitted, 'Prediction before fit')
        self.check_inputs(sample)
        return self.value


def get_spec(data, kind):
    if kind == 'all':
        # Request every column. Require the six base inputs, permit missing optional
        # features, and leave their values untouched. No imputation or learning.
        return ModelSpec('diagnostic_constant_all', tuple(s.name for s in data.catalog),
                         allow_missing=tuple(s.name for s in data.catalog if not s.required),
                         min_train_samples=1)
    return ModelSpec('diagnostic_constant_lag1', ('omie_es_lag1',), min_train_samples=1)


def experiment(store, data, plan, registry, prov, kind, phase):
    spec = get_spec(data, kind)
    constant = 0.0 if kind == 'all' else 1.0
    return run_experiment(store, data, plan, spec, lambda: ConstantProbe(constant, spec.features),
                          registry=registry, model_version='diagnostic-1',
                          parameters={'constant': constant, 'script_sha256': prov['script_sha256']},
                          code_revision=prov['code_revision'], code_dirty=prov['code_dirty'], phase=phase)


def result_of(artifact):
    return artifact['payload']['result']


def check_metrics(artifact):
    result = result_of(artifact)
    metrics = calculate_metrics(result)
    predictions = [p for f in result['folds'] for p in f['evaluation']['predictions']]
    errors = [abs(p['prediction_eur_mwh'] - p['actual_eur_mwh']) for p in predictions
              if p['actual_eur_mwh'] is not None]
    overall = metrics['overall']
    require(overall['predicted_days'] == len(predictions), 'Prediction count mismatch')
    require(overall['scored_days'] == len(errors), 'Scoring count mismatch')
    require(overall['predicted_days'] + overall['excluded_days'] == overall['nominal_days'],
            'Evaluation accounting mismatch')
    mae = overall['errors_eur_mwh']['mae']
    require(isclose(mae, fsum(errors) / len(errors), abs_tol=1e-10) if errors else mae is None,
            'Independent MAE check failed')
    return {'experiment_id': artifact['experiment_id'], 'overall': overall,
            'folds': [{'fold_id': f['fold']['id'], 'status': f['status'],
                       'training_nominal_days': f['training']['nominal_days'],
                       'training_used_days': f['training']['used_days'],
                       'evaluation_predicted_days': f['evaluation']['predicted_days'],
                       'evaluation_scorable_days': f['evaluation']['scorable_days']}
                      for f in result['folds']]}


def cli_query(registry, missing_db, *args):
    out = StringIO()
    with redirect_stdout(out):
        status = project_cli(['--db', str(missing_db), 'experiments', '--directory',
                              str(registry.directory), *args])
    require(status == 0, f'CLI query failed: {args[0]}')
    require(not missing_db.exists(), 'Offline CLI unexpectedly created a database')
    return json.loads(out.getvalue())


def check_offline(registry, missing_db, first_id, second_id, phase):
    # Reload both from disk, independently of the original results in memory.
    first, second = registry.get(first_id), registry.get(second_id)
    a, b = result_of(first), result_of(second)
    require(a['phase'] == b['phase'] == phase, 'Phase mismatch')
    left, right = check_metrics(first), check_metrics(second)
    compared = compare_results(a, b)
    expected_common = {p['date'] for f in a['folds'] for p in f['evaluation']['predictions']
                       if p['actual_eur_mwh'] is not None} & {
                       p['date'] for f in b['folds'] for p in f['evaluation']['predictions']
                       if p['actual_eur_mwh'] is not None}
    require(set(compared['common_dates']) == expected_common, 'Paired dates mismatch')
    require(compared['candidate_wins'] + compared['candidate_losses'] + compared['ties'] == len(expected_common),
            'Paired comparison accounting mismatch')
    require(cli_query(registry, missing_db, 'show', first_id) == first, 'CLI show mismatch')
    require(cli_query(registry, missing_db, 'metrics', first_id) == {'experiment_id': first_id, **calculate_metrics(a)}, 'CLI metrics mismatch')
    # CLI may append identifying fields; compare all API report fields.
    cli_comparison = cli_query(registry, missing_db, 'compare', first_id, second_id)
    require(all(cli_comparison.get(k) == v for k, v in compared.items()), 'CLI compare mismatch')
    require({first_id, second_id} <= {r['experiment_id'] for r in cli_query(
        registry, missing_db, 'list', '--phase', phase)}, 'CLI list missing experiment')
    return {'all_features': left, 'lag1_only': right,
            'paired_comparison': {k: v for k, v in compared.items() if k != 'common_dates'},
            'offline_registry_and_cli': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('GUESS_OMIE_DB', 'data/guess_omie_price.sqlite3')))
    parser.add_argument('--from', dest='start', type=date.fromisoformat, default=date(2023, 1, 18))
    parser.add_argument('--to', dest='end', type=date.fromisoformat, default=date(2023, 7, 31))
    parser.add_argument('--test-from', dest='test_start', type=date.fromisoformat, default=date(2023, 7, 1))
    parser.add_argument('--train-days', type=int, default=90)
    parser.add_argument('--validation-days', type=int, default=28)
    parser.add_argument('--strategy', choices=('expanding', 'sliding'), default='expanding')
    parser.add_argument('--gap-days', type=int, default=0)
    parser.add_argument('--cutoff', type=time.fromisoformat, default=time(12, 35))
    parser.add_argument('--policy', choices=POLICIES, default='reconstructed')
    parser.add_argument('--registry', type=Path, default=Path('data/audit/integral-experiments'))
    parser.add_argument('--rebuild', action='store_true', help='Rebuild the dataset on the same backup before replay')
    parser.add_argument('--pilot-test', action='store_true', help='Also exercise test execution on pre-2026 pilot dates only')
    args = parser.parse_args()
    if not (sys.platform.startswith('linux') or sys.platform == 'darwin'):
        parser.error('RSS measurement supports Linux and macOS')
    if not args.db.is_file():
        parser.error('Database file does not exist')
    if args.test_start > RESERVED_TEST or (args.pilot_test and args.end >= RESERVED_TEST):
        parser.error('The real reserved test (2026 onwards) must not be evaluated or enter validation')
    plan = build_split_plan(args.start, args.end, test_start=args.test_start, train_days=args.train_days,
                            validation_days=args.validation_days, strategy=args.strategy,
                            gap_days=args.gap_days, clock=args.cutoff)
    prov = provenance()
    timings = Timings()
    registry = ExperimentRegistry(args.registry)
    with TemporaryDirectory(prefix='guess-omie-integral-') as directory:
        copy = Path(directory) / 'snapshot.sqlite3'
        snapshot = timings.run('sqlite_backup_and_integrity', lambda: freeze_database(args.db, copy))
        require(snapshot >= prediction_cutoff(args.end, args.cutoff), 'Snapshot before last cutoff')
        backup_sha = timings.run('backup_sha256', lambda: sha_file(copy))
        store = SQLiteStore(copy)
        def build():
            return build_daily_dataset(store, args.start, args.end, snapshot_at=snapshot,
                                       policy=args.policy, clock=args.cutoff, include_market=True,
                                       include_energy=True, include_calendar=True)
        data = timings.run('dataset_build', build)
        summary = timings.run('dataset_coverage', lambda: dataset_summary(data))
        ids = {}
        phases = ('validation', 'test') if args.pilot_test else ('validation',)
        for phase in phases:
            ids[phase] = []
            for kind in ('all', 'lag1'):
                artifact = timings.run(f'{phase}_{kind}_run', lambda: experiment(
                    store, data, plan, registry, prov, kind, phase))
                ids[phase].append(artifact['experiment_id'])
                del artifact
        if args.rebuild:
            del data
            gc.collect()
            data = timings.run('dataset_rebuild', build)
            require(dataset_summary(data) == summary, 'Rebuilt dataset summary changed')
        replay = timings.run('validation_all_replay', lambda: experiment(
            store, data, plan, registry, prov, 'all', 'validation'))
        require(replay['experiment_id'] == ids['validation'][0], 'Experiment replay identity changed')
        del replay, data, store
        gc.collect()
        # Remove the frozen source before registry reads / metric calculations.
        copy.unlink()
        reports = {phase: timings.run(f'{phase}_offline_checks', lambda: check_offline(
            registry, Path(directory) / 'absent.sqlite3', *ids[phase], phase)) for phase in phases}
        # A zero-sample strict run may be expected; it does not exercise fitting.
        exercised = {phase: report['paired_comparison']['common_scored_days'] > 0
                     for phase, report in reports.items()}
        passed = args.policy == 'strict' or all(exercised.values())
        report = {'audit_version': '1', 'status': 'ok' if passed else 'insufficient_paired_scored_days',
                  'snapshot_at': snapshot.isoformat(), 'backup_sha256': backup_sha,
                  'source_backup_retained': False, 'policy': args.policy, 'code': prov,
                  'split_plan': plan.to_dict(), 'dataset': summary,
                  'experiments': reports, 'model_execution_exercised': exercised,
                  'replay': {'same_experiment_id': True, 'dataset_rebuilt': args.rebuild},
                  'timings': timings.entries, 'process_peak_rss_mib': peak_mib(),
                  'notes': ['RSS is the cumulative process high-water mark, not per-stage allocations.',
                            'Constant probes are plumbing diagnostics, not predictive baselines.',
                            'No 2026 test metrics are computed; full-range dataset summaries include coverage only.',
                            'Calendar uses installed rules, not historically verified publication.',
                            'A replay on this temporary backup is not a future reproduction guarantee.']}
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
