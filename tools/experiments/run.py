#!/usr/bin/env python3
"""Run forecasting models under the frozen phase 3 validation protocol."""

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory

import guess_omie_price

from guess_omie_price.backtesting.metrics import calculate_metrics
from guess_omie_price.backtesting.registry import (
    ExperimentRegistry,
    run_experiment,
)
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.models.baselines import (
    PERSISTENCE_MODEL_VERSION,
    PERSISTENCE_SPEC,
    PersistenceModel,
)
from guess_omie_price.storage.sqlite import SQLiteStore


PROTOCOL_VERSION = '1'

START = date(2023, 1, 18)
END = date(2026, 12, 21)
TEST_START = date(2026, 1, 1)
CUTOFF = time(12, 35)

TRAIN_DAYS = 365
VALIDATION_DAYS = 28

SNAPSHOT = datetime.fromisoformat(
    '2026-12-23T14:23:30.451000+00:00'
)

CORPUS_SHA256 = (
    'dd645a55d4546337c1d2d9cd9c9c8354'
    'dd5e476c17cb6b525b3c2666d5f67ee4'
)

DEFAULT_DB = Path('data/audit/corpus-final.sqlite3')
DEFAULT_AUDIT = Path(
    'data/audit/integral-full-reconstructed.json'
)
DEFAULT_REGISTRY = Path('data/experiments/phase3')

MODELS = {
    PERSISTENCE_SPEC.name: (
        PERSISTENCE_SPEC,
        PersistenceModel,
        PERSISTENCE_MODEL_VERSION,
        {},
    ),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def provenance():
    root = Path(__file__).resolve().parents[2]
    package = Path(guess_omie_price.__file__).resolve().parent

    require(
        package == root / 'guess_omie_price',
        'The installed package must resolve to this source tree',
    )

    revision = subprocess.check_output(
        ['git', '-C', str(root), 'rev-parse', 'HEAD'],
        text=True,
    ).strip()

    dirty = bool(subprocess.check_output(
        ['git', '-C', str(root), 'status', '--porcelain'],
        text=True,
    ).strip())

    require(
        not dirty,
        'Commit pending changes before registering experiments',
    )

    return revision


def protocol_plan():
    return build_split_plan(
        START,
        END,
        test_start=TEST_START,
        train_days=TRAIN_DAYS,
        validation_days=VALIDATION_DAYS,
        strategy='expanding',
        gap_days=0,
        clock=CUTOFF,
    )


def load_reference_audit(path, plan):
    audit = json.loads(path.read_text(encoding='utf-8'))

    require(audit['status'] == 'ok', 'Reference audit failed')

    require(
        audit['policy'] == 'reconstructed',
        'Unexpected reference audit policy',
    )

    require(
        audit['backup_sha256'] == CORPUS_SHA256,
        'Unexpected reference corpus',
    )

    require(
        datetime.fromisoformat(audit['snapshot_at']) == SNAPSHOT,
        'Unexpected reference snapshot',
    )

    require(
        audit['split_plan'] == json.loads(
            json.dumps(plan.to_dict())
        ),
        'Split plan differs from the reference audit',
    )

    return audit


def copy_corpus(source, destination):
    require(source.is_file(), 'Frozen corpus does not exist')

    shutil.copyfile(source, destination)

    require(
        sha_file(destination) == CORPUS_SHA256,
        'Frozen corpus SHA-256 mismatch',
    )

    with closing(sqlite3.connect(
        destination.resolve().as_uri() + '?mode=ro',
        uri=True,
    )) as db:
        require(
            db.execute('PRAGMA user_version').fetchone()[0] == 3,
            'Unexpected SQLite schema',
        )

        require(
            db.execute('PRAGMA integrity_check').fetchall()
            == [('ok',)],
            'SQLite integrity check failed',
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        '--model',
        choices=tuple(MODELS),
        default=PERSISTENCE_SPEC.name,
    )

    parser.add_argument(
        '--policy',
        choices=('reconstructed', 'strict'),
        default='reconstructed',
    )

    parser.add_argument(
        '--db',
        type=Path,
        default=DEFAULT_DB,
    )

    parser.add_argument(
        '--audit',
        type=Path,
        default=DEFAULT_AUDIT,
    )

    parser.add_argument(
        '--registry',
        type=Path,
        default=DEFAULT_REGISTRY,
    )

    args = parser.parse_args()

    revision = provenance()
    plan = protocol_plan()
    audit = load_reference_audit(args.audit, plan)

    spec, factory, version, parameters = MODELS[args.model]

    with TemporaryDirectory(
        prefix='guess-omie-experiment-'
    ) as directory:

        copy = Path(directory) / 'corpus.sqlite3'

        print('Verifying frozen corpus...', file=sys.stderr)
        copy_corpus(args.db, copy)

        store = SQLiteStore(copy)

        print('Building point-in-time dataset...', file=sys.stderr)

        dataset = build_daily_dataset(
            store,
            START,
            END,
            snapshot_at=SNAPSHOT,
            policy=args.policy,
            clock=CUTOFF,
            include_market=True,
            include_energy=True,
            include_calendar=True,
        )

        require(
            len(dataset.catalog) == 105,
            'Unexpected feature catalog size',
        )

        require(
            dataset.calendar_metadata
            == audit['dataset']['calendar_metadata'],
            'Calendar rules differ from the reference audit',
        )

        registry = ExperimentRegistry(args.registry)

        print(
            f'Running validation: {args.model} ({args.policy})',
            file=sys.stderr,
        )

        artifact = run_experiment(
            store,
            dataset,
            plan,
            spec,
            factory,
            registry=registry,
            model_version=version,
            parameters=parameters,
            code_revision=revision,
            code_dirty=False,
            phase='validation',
        )

    result = artifact['payload']['result']

    require(
        result['phase'] == 'validation',
        'Unexpected experiment phase',
    )

    metrics = calculate_metrics(result)

    report = {
        'protocol_version': PROTOCOL_VERSION,
        'experiment_id': artifact['experiment_id'],
        'model': args.model,
        'model_version': version,
        'policy': args.policy,
        'phase': 'validation',
        'snapshot_at': SNAPSHOT.isoformat(),
        'corpus_sha256': CORPUS_SHA256,
        'code_revision': revision,
        'overall': metrics['overall'],
    }

    print(json.dumps(report, indent=2, allow_nan=False))

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
