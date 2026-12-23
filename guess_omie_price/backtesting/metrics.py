"""Read-only evaluation of engine results; no model fitting or data acquisition."""
from collections import Counter
from datetime import date, timedelta
from math import hypot, isfinite, sqrt
from numbers import Real
from statistics import mean, median

from guess_omie_price.backtesting.engine import ENGINE_VERSION, PHASES

METRICS_VERSION = '1'
_PROTOCOL_KEYS = ('engine_version', 'dataset_version', 'policy_version', 'policy',
                  'snapshot_at', 'phase', 'split_plan', 'evaluation_label_basis')


def _number(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise ValueError('Expected a finite numerical price or error')
    return float(value)


def _quantile(ordered, probability):
    """Linear interpolation at zero-based index (n-1)*p, including n=1."""
    index = (len(ordered) - 1) * probability
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _error(prediction):
    return _number(prediction['prediction_eur_mwh'] - prediction['actual_eur_mwh'])


def _errors(predictions):
    errors = [_error(p) for p in predictions if p['actual_eur_mwh'] is not None]
    result = dict.fromkeys(('mae', 'rmse', 'bias', 'median_absolute_error',
                            'p90_absolute_error', 'p95_absolute_error', 'max_absolute_error'))
    if errors:
        absolute = sorted(map(abs, errors))
        # Scale before squaring to avoid overflow for otherwise finite errors.
        rmse = hypot(*(e / sqrt(len(errors)) for e in errors))
        result.update(mae=mean(absolute), rmse=rmse, bias=mean(errors),
                      median_absolute_error=median(absolute),
                      p90_absolute_error=_quantile(absolute, .90),
                      p95_absolute_error=_quantile(absolute, .95),
                      max_absolute_error=absolute[-1])
    return {'scored_days': len(errors), **result}


def _days(window):
    start, end = date.fromisoformat(window['from']), date.fromisoformat(window['to'])
    size = (end - start).days + 1
    if size < 1 or window['days'] != size:
        raise ValueError('Invalid evaluation date range')
    return {(start + timedelta(days=i)).isoformat() for i in range(size)}


def _index(result):
    """Check engine evaluation accounting; return ordered folds and date index."""
    try:
        if result['engine_version'] != ENGINE_VERSION or result['phase'] not in PHASES:
            raise ValueError('Unsupported engine result or phase')
        plan = result['split_plan']
        planned = plan['validation'] if result['phase'] == 'validation' else [plan['test']]
        if not planned or len(result['folds']) != len(planned):
            raise ValueError('Evaluation folds do not match split plan')
        index, seen, folds = {}, set(), []
        for entry, fold in zip(result['folds'], planned, strict=True):
            if entry['fold'] != fold or fold['role'] != result['phase']:
                raise ValueError('Evaluation fold does not match split plan')
            evaluation = entry['evaluation']
            nominal = _days(fold['evaluation'])
            if nominal & seen:
                raise ValueError('Overlapping evaluation dates')
            seen |= nominal
            predictions, excluded = evaluation['predictions'], evaluation['excluded']
            accounted = set()
            for row in predictions:
                day = row['date']
                if day not in nominal or day in accounted:
                    raise ValueError('Unexpected or duplicate evaluation date')
                accounted.add(day)
                _number(row['prediction_eur_mwh'])
                if row['actual_eur_mwh'] is not None:
                    _number(row['actual_eur_mwh'])
                    _error(row)
                label = row['label']
                if label['value'] != row['actual_eur_mwh']:
                    raise ValueError('Evaluation label does not match actual price')
                if (not isinstance(label['evidence_sha256'], str) or
                        len(label['evidence_sha256']) != 64 or
                        any(c not in '0123456789abcdef' for c in label['evidence_sha256'])):
                    raise ValueError('Invalid evaluation label fingerprint')
                if type(row['features_reconstructed']) is not bool:
                    raise ValueError('Invalid feature reconstruction flag')
                if type(label['reconstructed_periods']) is not int or label['reconstructed_periods'] < 0:
                    raise ValueError('Invalid label reconstruction count')
                index[day] = row
            for row in excluded:
                day = row['date']
                if day not in nominal or day in accounted:
                    raise ValueError('Unexpected or duplicate evaluation date')
                accounted.add(day)
                if not isinstance(row['reason'], str) or not row['reason']:
                    raise ValueError('Invalid exclusion reason')
            scored = sum(p['actual_eur_mwh'] is not None for p in predictions)
            counts = {'nominal_days': len(nominal), 'predicted_days': len(predictions),
                      'scorable_days': scored, 'unscorable_days': len(predictions) - scored,
                      'excluded_days': len(excluded)}
            if accounted != nominal or any(evaluation[k] != v for k, v in counts.items()):
                raise ValueError('Inconsistent evaluation coverage')
            folds.append((fold, predictions, excluded, len(nominal)))
        return folds, index, seen
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Malformed engine evaluation result') from exc


def _summary(predictions, excluded, nominal):
    accuracy = _errors(predictions)
    scored = accuracy['scored_days']
    predicted = len(predictions)
    return {'nominal_days': nominal, 'predicted_days': predicted, 'scored_days': scored,
            'unscorable_days': predicted - scored, 'excluded_days': len(excluded),
            'prediction_coverage': predicted / nominal if nominal else None,
            'scoring_coverage': scored / nominal if nominal else None,
            'scored_prediction_share': scored / predicted if predicted else None,
            'excluded_by_reason': dict(sorted(Counter(row['reason'] for row in excluded).items())),
            'predictions_with_reconstructed_features': sum(p['features_reconstructed'] for p in predictions),
            'scored_with_reconstructed_features': sum(p['features_reconstructed'] for p in predictions
                                                       if p['actual_eur_mwh'] is not None),
            'scored_with_reconstructed_labels': sum(bool(p['label']['reconstructed_periods']) for p in predictions
                                                    if p['actual_eur_mwh'] is not None),
            'errors_eur_mwh': accuracy}


def calculate_metrics(result):
    """Pool all scored days, not fold averages. Empty error metrics are null."""
    folds, index, seen = _index(result)
    return {'metrics_version': METRICS_VERSION, 'phase': result['phase'],
            'policy': result['policy'], 'snapshot_at': result['snapshot_at'],
            'model': result['model']['name'], 'evaluation_label_basis': result['evaluation_label_basis'],
            'overall': _summary(list(index.values()), [r for _, _, rows, _ in folds for r in rows], len(seen)),
            'folds': [{'fold_id': fold['id'], **_summary(p, e, n)} for fold, p, e, n in folds]}


def compare_results(reference, candidate):
    """Paired comparison on common scored dates and identical label evidence.

    Other aspects (features, hyperparameters, model versions) can differ.
    No result from another phase, snapshot or split plan is pooled here.
    """
    _, left, nominal = _index(reference)
    _, right, _ = _index(candidate)
    for key in _PROTOCOL_KEYS:
        if reference.get(key) != candidate.get(key):
            raise ValueError(f'Incompatible comparison protocol: {key}')
    # Calendar can be disabled for one model in an ablation study.
    a, b = reference.get('calendar_metadata'), candidate.get('calendar_metadata')
    if a is not None and b is not None and a != b:
        raise ValueError('Incompatible calendar metadata')
    for day in left.keys() & right.keys():
        x, y = left[day], right[day]
        if (x['cutoff'] != y['cutoff'] or x['actual_eur_mwh'] != y['actual_eur_mwh'] or
                x['label'] != y['label']):
            raise ValueError(f'Incompatible evaluation label or cutoff for {day}')
    scored_left = {day for day, p in left.items() if p['actual_eur_mwh'] is not None}
    scored_right = {day for day, p in right.items() if p['actual_eur_mwh'] is not None}
    common = sorted(scored_left & scored_right)
    paired_left, paired_right = [left[d] for d in common], [right[d] for d in common]
    ref, cand = _errors(paired_left), _errors(paired_right)
    wins = sum(abs(_error(y)) < abs(_error(x)) for x, y in zip(paired_left, paired_right, strict=True))
    ties = sum(abs(_error(y)) == abs(_error(x)) for x, y in zip(paired_left, paired_right, strict=True))
    return {'metrics_version': METRICS_VERSION, 'phase': reference['phase'], 'policy': reference['policy'],
            'snapshot_at': reference['snapshot_at'], 'evaluation_label_basis': reference['evaluation_label_basis'],
            'nominal_days': len(nominal), 'common_scored_days': len(common), 'common_dates': common,
            'common_scoring_coverage': len(common) / len(nominal),
            'reference_only_scored_days': len(scored_left - scored_right),
            'candidate_only_scored_days': len(scored_right - scored_left),
            'neither_scored_days': len(nominal - scored_left - scored_right),
            'reference': {'model': reference['model']['name'], 'overall': calculate_metrics(reference)['overall'],
                          'common_errors_eur_mwh': ref},
            'candidate': {'model': candidate['model']['name'], 'overall': calculate_metrics(candidate)['overall'],
                          'common_errors_eur_mwh': cand},
            'candidate_minus_reference': {k: _number(cand[k] - ref[k]) if common else None
                                          for k in ('mae', 'rmse', 'bias')},
            'mae_skill': _number(1 - cand['mae'] / ref['mae']) if common and ref['mae'] > 0 else None,
            'candidate_wins': wins, 'candidate_losses': len(common) - wins - ties, 'ties': ties,
            'candidate_win_share': wins / len(common) if common else None}
