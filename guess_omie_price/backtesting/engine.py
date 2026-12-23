"""Run isolated chronological folds with separately selected training labels."""
from dataclasses import asdict
from datetime import timedelta
from functools import lru_cache
from math import isfinite
from numbers import Real
from types import MappingProxyType
from weakref import ref

from guess_omie_price.backtesting.fingerprints import fingerprint
from guess_omie_price.backtesting.model import InputSample, ModelSpec, TrainingSample
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.dataset.availability import POLICIES, POLICY_VERSION, prediction_cutoff
from guess_omie_price.dataset.daily import DATASET_VERSION
from guess_omie_price.dataset.selection import select_feature_versions
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import as_utc

ENGINE_VERSION = '2'
PHASES = ('validation', 'test')


def _days(window):
    return (window.start + timedelta(days=i) for i in range(window.days))


def _validate(dataset, plan, spec):
    # Reject hand-built plans with altered ranges or fitting cutoffs.
    canonical = build_split_plan(plan.corpus.start, plan.corpus.end,
                                 test_start=plan.test.evaluation.start,
                                 train_days=plan.train_days, validation_days=plan.validation_days,
                                 strategy=plan.strategy, gap_days=plan.gap_days, clock=plan.clock)
    if canonical != plan:
        raise ValueError('Split plan does not match its chronological configuration')
    if (dataset.start, dataset.end, dataset.clock) != (plan.corpus.start, plan.corpus.end, plan.clock):
        raise ValueError('Dataset range and cutoff must match the split plan')
    if dataset.policy not in POLICIES or as_utc(dataset.snapshot_at) < prediction_cutoff(dataset.end, dataset.clock):
        raise ValueError('Invalid dataset policy or snapshot')
    if tuple(row.day for row in dataset.rows) != tuple(_days(plan.corpus)):
        raise ValueError('Dataset must contain exactly one ordered row per calendar day')
    names = {item.name for item in dataset.catalog}
    if len(names) != len(dataset.catalog) or not set(spec.features) <= names:
        raise ValueError('Model features must be unique and present in the dataset catalog')
    for row in dataset.rows:
        if row.cutoff != prediction_cutoff(row.day, dataset.clock):
            raise ValueError(f'Invalid prediction cutoff for {row.day}')
        if not set(spec.features) <= row.features.keys():
            raise ValueError(f'Missing declared feature columns for {row.day}')


def _inputs(row, spec, dataset):
    values = {}
    missing = []
    reconstructed = False
    delivery_start = omie.delivery_intervals(row.day)[0][0]
    for name in spec.features:
        feature = row.features[name]
        value = feature.value
        if value is None:
            if name not in spec.allow_missing:
                missing.append(name)
        else:
            if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
                raise ValueError(f'Invalid input {name} for {row.day}')
            if not feature.quality.complete:
                raise ValueError(f'Incomplete input {name} for {row.day}')
            for selected in feature.selected:
                if (selected.availability.effective_at > row.cutoff
                        or selected.observation.retrieved_at > dataset.snapshot_at
                        or (dataset.policy == 'strict' and selected.availability.reconstructed)):
                    raise ValueError(f'Ineligible input evidence for {row.day}: {name}')
                if (selected.observation.source == omie.SOURCE
                        and selected.observation.indicator == omie.INDICATOR
                        and selected.observation.delivery_end > delivery_start):
                    raise ValueError(f'Target-day or future OMIE input for {row.day}: {name}')
            reconstructed |= bool(feature.quality.reconstructed)
            if dataset.policy == 'strict' and reconstructed:
                raise ValueError(f'Reconstructed input in strict dataset for {row.day}')
        values[name] = value
    return InputSample(row.day, MappingProxyType(values)), missing, reconstructed


class _Labels:
    def __init__(self, store, dataset):
        self.dataset = dataset
        # Cache raw candidates only. A later fold must reconsider availability.
        self.versions = lru_cache(maxsize=2048)(store.versions)
        # Repeated labels across expanding folds often select identical evidence.
        self.evidence_digest = lru_cache(maxsize=2048)(
            lambda selected: fingerprint([asdict(item) for item in selected]))

    def at(self, day, fold):
        intervals = omie.delivery_intervals(day)
        selected = select_feature_versions(
            self, omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
            delivery_day=fold.evaluation.start,
            delivery_from=intervals[0][0], delivery_to=intervals[-1][1],
            snapshot_at=self.dataset.snapshot_at, policy=self.dataset.policy,
            clock=self.dataset.clock)
        rows = [item.observation for item in selected]
        value = omie.daily_price(rows, day, 'ES') if omie.complete_day(rows, day, 'ES') else None
        effective = max((item.availability.effective_at for item in selected), default=None)
        return {'value': value, 'basis': 'fit_cutoff', 'cutoff': fold.fit_cutoff.isoformat(),
                'periods': len(rows), 'expected_periods': len(intervals),
                'revisions': _revisions(rows),
                'reconstructed_periods': sum(item.availability.reconstructed for item in selected),
                'latest_effective_at': effective.isoformat() if effective else None,
                'evidence_sha256': self.evidence_digest(tuple(selected))}


def _revisions(rows):
    return sorted({row.source_revision for row in rows}, key=lambda value: value or 0)


def _retrospective(row):
    return {'value': row.target.value, 'basis': 'snapshot', 'cutoff': None,
            'periods': len(row.target.observations), 'expected_periods': row.target.quality.expected,
            'revisions': _revisions(row.target.observations),
            'reconstructed_periods': 0, 'latest_effective_at': None,
            'evidence_sha256': fingerprint([asdict(obs) for obs in row.target.observations])}


def _excluded(day, reason, **details):
    return {'date': day.isoformat(), 'reason': reason, **details}


def run_backtest(store, dataset, plan, spec: ModelSpec, model_factory, *, phase='validation'):
    """Run only validation by default; reserved test requires explicit opt-in.

    The dataset must come from the point-in-time builder; this function checks
    its alignment and requested input evidence, not arbitrary external code.
    No evaluation labels are supplied to fit/predict. Validation labels are
    selected as of the final fitting cutoff; test labels are retrospective.
    """
    if phase not in PHASES:
        raise ValueError(f'Unsupported backtest phase: {phase}')
    _validate(dataset, plan, spec)
    rows = {row.day: row for row in dataset.rows}
    labels = _Labels(store, dataset)
    folds = plan.validation if phase == 'validation' else (plan.test,)
    results = []

    input_digests = {}

    @lru_cache(maxsize=None)
    def inputs_for(day):
        row = rows[day]
        inputs = _inputs(row, spec, dataset)
        # Fingerprint only the declared features of rows actually inspected
        # in this phase, including missing inputs. No retrospective targets.
        input_digests[day.isoformat()] = fingerprint({
            'date': day, 'cutoff': row.cutoff,
            'features': {name: asdict(row.features[name]) for name in spec.features},
        })
        return inputs

    models = []  # Track surviving identities without retaining fitted models unnecessarily.
    for fold in folds:
        samples, admitted, train_excluded = [], [], []
        for day in _days(fold.train):
            inputs, missing, reconstructed = inputs_for(day)
            if missing:
                train_excluded.append(_excluded(day, 'missing_features', features=missing))
                continue
            label = labels.at(day, fold)
            if label['value'] is None:
                train_excluded.append(_excluded(day, 'training_label_unavailable', label=label))
                continue
            samples.append(TrainingSample(inputs, label['value']))
            admitted.append({'date': day.isoformat(), 'label': label,
                             'features_reconstructed': reconstructed})

        predictions, evaluation_excluded = [], []
        enough = len(samples) >= spec.min_train_samples
        if enough:
            model = model_factory()
            if any(model is previous() for previous in models):
                raise ValueError('Model factory reused an instance across folds')
            try:
                models.append(ref(model))
            except TypeError:
                # Some slotted models cannot be weakly referenced.
                models.append(lambda model=model: model)
            model.fit(tuple(samples))
        for day in _days(fold.evaluation):
            if not enough:
                evaluation_excluded.append(_excluded(day, 'insufficient_training_samples'))
                continue
            row = rows[day]
            inputs, missing, reconstructed = inputs_for(day)
            if missing:
                evaluation_excluded.append(_excluded(day, 'missing_features', features=missing))
                continue
            predicted = model.predict(inputs)
            if isinstance(predicted, bool) or not isinstance(predicted, Real) or not isfinite(predicted):
                raise ValueError(f'Model returned a non-finite or non-numeric prediction for {day}')
            # Missing evaluation outcomes do not influence prediction eligibility.
            label = labels.at(day, plan.test) if phase == 'validation' else _retrospective(row)
            predictions.append({'date': day.isoformat(), 'cutoff': row.cutoff.isoformat(),
                                'prediction_eur_mwh': float(predicted), 'actual_eur_mwh': label['value'],
                                'features_reconstructed': reconstructed, 'label': label})
        scored = sum(item['actual_eur_mwh'] is not None for item in predictions)
        results.append({'fold': fold.to_dict(), 'status': 'fitted' if enough else 'insufficient_training_samples',
                        'training': {'nominal_days': fold.train.days, 'used_days': len(samples),
                                     'excluded_days': len(train_excluded), 'samples': admitted,
                                     'excluded': train_excluded},
                        'evaluation': {'nominal_days': fold.evaluation.days, 'predicted_days': len(predictions),
                                       'scorable_days': scored, 'unscorable_days': len(predictions)-scored,
                                       'excluded_days': len(evaluation_excluded), 'predictions': predictions,
                                       'excluded': evaluation_excluded}})
    # Do not include results for the other phase or any of its labels.
    return {'engine_version': ENGINE_VERSION, 'dataset_version': DATASET_VERSION,
            'policy_version': POLICY_VERSION, 'policy': dataset.policy,
            'snapshot_at': dataset.snapshot_at.isoformat(), 'phase': phase,
            'model': asdict(spec), 'split_plan': plan.to_dict(),
            'feature_catalog': [asdict(next(item for item in dataset.catalog if item.name == name))
                                for name in spec.features],
            'evaluation_label_basis': 'final_fit_cutoff' if phase == 'validation' else 'snapshot',
            'calendar_metadata': dataset.calendar_metadata,
            'input_fingerprint': {'sha256': fingerprint(input_digests),
                                  'days': len(input_digests),
                                  'scope': 'inspected_declared_features_and_evidence'},
            'folds': results}
