"""Local, content-addressed experiment artifacts, independent of SQLite."""
import json
import os
import platform
import re
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

from guess_omie_price.backtesting.engine import ENGINE_VERSION, PHASES, run_backtest
from guess_omie_price.backtesting.fingerprints import canonical_json, fingerprint

REGISTRY_VERSION = '1'
DEFAULT_DIRECTORY = Path('data/experiments')
PACKAGES = ('guess-omie-price', 'requests', 'urllib3', 'pandas', 'openpyxl', 'tzdata', 'holidays')
_SHA256 = re.compile(r'[0-9a-f]{64}')


def _json_parameters(value):
    """Accept only genuine JSON data (no coerced keys, paths or opaque objects)."""
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValueError('Model parameter keys must be strings')
        return {key: _json_parameters(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_parameters(item) for item in value]
    if value is None or type(value) in (str, bool, int, float):
        return value
    raise ValueError('Model parameters must be JSON values')


def _environment(extra_packages):
    if isinstance(extra_packages, str):
        raise ValueError('extra_packages must be a sequence of package names')
    names = (*PACKAGES, *extra_packages)
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError('Package names must be nonempty strings')
    versions = {}
    for name in sorted(set(names)):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    return {'python': platform.python_version(), 'implementation': platform.python_implementation(),
            'system': platform.system(), 'machine': platform.machine(), 'packages': versions}


def _provenance(*, model_version, parameters, code_revision, code_dirty, random_seed, extra_packages):
    for name, value in (('model_version', model_version), ('code_revision', code_revision)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{name} must be a nonempty string')
    if type(code_dirty) is not bool:
        raise ValueError('code_dirty must explicitly be True or False')
    if random_seed is not None and type(random_seed) is not int:
        raise ValueError('random_seed must be an integer or None')
    if not isinstance(parameters, dict):
        raise ValueError('parameters must be a JSON object')
    # Copy before running the factory; reject nonfinite numbers immediately.
    parameters = _json_parameters(parameters)
    canonical_json(parameters)
    return {'model_version': model_version, 'parameters': parameters, 'code_revision': code_revision,
            'code_dirty': code_dirty, 'random_seed': random_seed,
            'environment': _environment(extra_packages)}


def _configuration(result, provenance):
    return {'provenance': provenance, 'protocol': {
        key: value for key, value in result.items() if key not in ('folds', 'input_fingerprint')}}


class ExperimentRegistry:
    """Save completed runs atomically; identical content has one identity.

    An ID verifies the payload, not the authenticity of its author or code.
    The first registration timestamp is outside that content identity.
    """
    def __init__(self, directory=DEFAULT_DIRECTORY):
        self.directory = Path(directory)

    def _path(self, experiment_id):
        if not isinstance(experiment_id, str) or not _SHA256.fullmatch(experiment_id):
            raise ValueError('Experiment ID must be a full lowercase SHA-256 digest')
        return self.directory / f'{experiment_id}.json'

    def _save(self, result, provenance):
        if result.get('engine_version') != ENGINE_VERSION or result.get('phase') not in PHASES:
            raise ValueError('Unsupported engine result')
        payload = {'registry_version': REGISTRY_VERSION,
                   'configuration_sha256': fingerprint(_configuration(result, provenance)),
                   'provenance': provenance, 'result': result}
        # Normalize tuple/list representations before returning or persisting.
        payload = json.loads(canonical_json(payload))
        experiment_id = fingerprint(payload)
        path = self._path(experiment_id)
        artifact = {'experiment_id': experiment_id, 'created_at': datetime.now(UTC).isoformat(),
                    'payload': payload}
        self.directory.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return self.get(experiment_id)
        temporary = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory,
                                    prefix='.experiment-', suffix='.tmp', delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(artifact, handle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            try:
                # Publish a complete file without replacing an existing artifact,
                # even if another writer registers the same content concurrently.
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return self.get(experiment_id)

    def get(self, experiment_id):
        path = self._path(experiment_id)
        artifact = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(artifact, dict) or set(artifact) != {'experiment_id', 'created_at', 'payload'}:
            raise ValueError(f'Invalid experiment envelope: {experiment_id}')
        payload = artifact['payload']
        if (artifact['experiment_id'] != experiment_id or not isinstance(payload, dict)
                or fingerprint(payload) != experiment_id):
            raise ValueError(f'Experiment integrity check failed: {experiment_id}')
        if payload.get('registry_version') != REGISTRY_VERSION:
            raise ValueError('Unsupported experiment registry version')
        try:
            created = datetime.fromisoformat(artifact['created_at'])
        except (TypeError, ValueError) as exc:
            raise ValueError('Invalid experiment creation timestamp') from exc
        if created.utcoffset() is None:
            raise ValueError('Experiment creation timestamp must include a timezone')
        return artifact

    def list(self, *, phase=None):
        if phase is not None and phase not in PHASES:
            raise ValueError(f'Unsupported backtest phase: {phase}')
        summaries = []
        for path in sorted(self.directory.glob('*.json')):
            if not _SHA256.fullmatch(path.stem):
                continue
            artifact = self.get(path.stem)
            payload = artifact['payload']
            result = payload['result']
            if phase is not None and result['phase'] != phase:
                continue
            summaries.append({'experiment_id': artifact['experiment_id'], 'created_at': artifact['created_at'],
                              'configuration_sha256': payload['configuration_sha256'],
                              'model': result['model']['name'], 'model_version': payload['provenance']['model_version'],
                              'phase': result['phase'], 'policy': result['policy'], 'snapshot_at': result['snapshot_at'],
                              'folds': len(result['folds']),
                              'predicted_days': sum(f['evaluation']['predicted_days'] for f in result['folds']),
                              'scorable_days': sum(f['evaluation']['scorable_days'] for f in result['folds'])})
        return sorted(summaries, key=lambda row: (row['created_at'], row['experiment_id']))


def run_experiment(store, dataset, plan, spec, model_factory, *, registry,
                   model_version, parameters, code_revision, code_dirty,
                   random_seed=None, extra_packages=(), phase='validation'):
    """Register a successful engine execution; never trigger the reserved test implicitly.

    Code identity, parameters and seed are declared by the caller. The factory
    must actually apply those parameters and seed; the registry cannot enforce it.
    """
    provenance = _provenance(model_version=model_version, parameters=parameters,
                             code_revision=code_revision, code_dirty=code_dirty,
                             random_seed=random_seed, extra_packages=extra_packages)
    result = run_backtest(store, dataset, plan, spec, model_factory, phase=phase)
    return registry._save(result, provenance)
