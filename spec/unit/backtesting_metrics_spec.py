import json
from copy import deepcopy
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from math import isclose, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

from mamba import description, it

from guess_omie_price.backtesting.metrics import calculate_metrics, compare_results
from guess_omie_price.backtesting.model import ModelSpec
from guess_omie_price.backtesting.registry import ExperimentRegistry, run_experiment
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.cli import main
from guess_omie_price.dataset.availability import local_at, prediction_cutoff
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.sources import omie
from guess_omie_price.sources.base import Observation
from guess_omie_price.storage.sqlite import SQLiteStore

START = date(2025, 3, 26)
DAY = timedelta(days=1)
END = START + 8 * DAY
PLAN = build_split_plan(START, END, test_start=START+7*DAY,
                        train_days=2, validation_days=3)
DAYS = [(START+i*DAY).isoformat() for i in range(2, 7)]
SNAPSHOT = datetime(2026, 12, 23, 12, tzinfo=UTC)
FEATURE = 'omie_es_lag1'


def result(pairs, *, name='reference', phase='validation'):
    """Engine-shaped fixture: absent date => excluded; (forecast, None) => unscored."""
    folds = PLAN.validation if phase == 'validation' else (PLAN.test,)
    entries = []
    for fold in folds:
        predicted, excluded = [], []
        for i in range(fold.evaluation.days):
            day = fold.evaluation.start + i*DAY
            key = day.isoformat()
            if key not in pairs:
                excluded.append({'date': key, 'reason': 'missing_features'})
                continue
            forecast, actual = pairs[key]
            predicted.append({'date': key, 'cutoff': prediction_cutoff(day).isoformat(),
                              'prediction_eur_mwh': forecast, 'actual_eur_mwh': actual,
                              'features_reconstructed': False,
                              'label': {'value': actual, 'reconstructed_periods': 0,
                                        'evidence_sha256': 'a'*64}})
        scored = sum(p['actual_eur_mwh'] is not None for p in predicted)
        entries.append({'fold': fold.to_dict(), 'evaluation': {
            'nominal_days': fold.evaluation.days, 'predicted_days': len(predicted),
            'scorable_days': scored, 'unscorable_days': len(predicted)-scored,
            'excluded_days': len(excluded), 'predictions': predicted, 'excluded': excluded}})
    return {'engine_version': '2', 'dataset_version': '5', 'policy_version': '2',
            'phase': phase, 'policy': 'strict', 'snapshot_at': SNAPSHOT.isoformat(),
            'split_plan': PLAN.to_dict(), 'model': {'name': name}, 'calendar_metadata': None,
            'evaluation_label_basis': 'final_fit_cutoff' if phase == 'validation' else 'snapshot',
            'folds': entries}


def rejects(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError('Expected ValueError')


def pair(a, b):
    return dict(zip(DAYS, zip(a, b)))


with description('Backtesting accuracy and coverage'):
    with it('computes signed errors, MAE, RMSE and absolute error distribution with zero and negative prices'):
        r = result(pair([-5, 0, 7, 12, 20], [-10, 0, 10, 10, 10]))
        m = calculate_metrics(r)['overall']['errors_eur_mwh']
        assert m['scored_days'] == 5
        assert m['mae'] == 4 and m['bias'] == 2.8
        assert isclose(m['rmse'], sqrt(138/5))
        assert m['median_absolute_error'] == 3
        assert isclose(m['p90_absolute_error'], 8)
        assert isclose(m['p95_absolute_error'], 9)
        assert m['max_absolute_error'] == 10

    with it('pools days rather than averaging unequal fold metrics'):
        r = result(pair([1, 1, 1, 9, 9], [0]*5))
        m = calculate_metrics(r)
        assert [f['errors_eur_mwh']['mae'] for f in m['folds']] == [1, 9]
        assert m['overall']['errors_eur_mwh']['mae'] == 21/5
        assert isclose(m['overall']['errors_eur_mwh']['rmse'], sqrt(165/5))

    with it('separates predicted, scorable, unscorable and excluded days'):
        r = result({DAYS[0]: (2, 1), DAYS[1]: (3, None), DAYS[4]: (1, 1)})
        m = calculate_metrics(r)['overall']
        assert (m['nominal_days'], m['predicted_days'], m['scored_days'], m['unscorable_days'], m['excluded_days']) == (5, 3, 2, 1, 2)
        assert m['prediction_coverage'] == .6 and m['scoring_coverage'] == .4
        assert m['scored_prediction_share'] == 2/3
        assert m['excluded_by_reason'] == {'missing_features': 2}
        assert m['errors_eur_mwh']['mae'] == .5

    with it('returns null errors and undefined ratios for empty scored samples'):
        m = calculate_metrics(result({}))['overall']
        assert m['prediction_coverage'] == m['scoring_coverage'] == 0
        assert m['scored_prediction_share'] is None
        assert all(v is None for k, v in m['errors_eur_mwh'].items() if k != 'scored_days')
        m = calculate_metrics(result({DAYS[0]: (1, None)}))['overall']
        assert m['predicted_days'] == 1 and m['scored_prediction_share'] == 0
        assert m['errors_eur_mwh']['rmse'] is None

    with it('handles one scored day, perfect predictions and nonnegative RMSE'):
        m = calculate_metrics(result({DAYS[0]: (-5, -5)}))['overall']['errors_eur_mwh']
        assert all(v == 0 for k, v in m.items() if k != 'scored_days')
        m = calculate_metrics(result({DAYS[0]: (-7, 0)}))['overall']['errors_eur_mwh']
        assert m['bias'] == -7 and m['mae'] == m['rmse'] == m['p95_absolute_error'] == 7

    with it('counts reconstructed input and label evidence separately'):
        r = result({DAYS[0]: (1, 2), DAYS[1]: (4, None)})
        r['policy'] = 'reconstructed'
        p, q = r['folds'][0]['evaluation']['predictions']
        p['features_reconstructed'] = q['features_reconstructed'] = True
        p['label']['reconstructed_periods'] = 24
        m = calculate_metrics(r)['overall']
        assert m['predictions_with_reconstructed_features'] == 2
        assert m['scored_with_reconstructed_features'] == m['scored_with_reconstructed_labels'] == 1

    with it('rejects invalid numbers including booleans, NaN and infinity'):
        for bad in (True, float('nan'), float('inf'), '4'):
            rejects(lambda: calculate_metrics(result({DAYS[0]: (bad, 1)})))
            rejects(lambda: calculate_metrics(result({DAYS[0]: (1, bad)})))

    with it('rejects duplicate days, altered fold ranges and inconsistent counts'):
        r = result({DAYS[0]: (1, 2)})
        invalid = deepcopy(r)
        invalid['folds'][0]['evaluation']['predictions'].append(invalid['folds'][0]['evaluation']['predictions'][0])
        rejects(lambda: calculate_metrics(invalid))
        invalid = deepcopy(r)
        invalid['folds'][0]['fold']['id'] = 'wrong'
        rejects(lambda: calculate_metrics(invalid))
        invalid = deepcopy(r)
        invalid['folds'][0]['evaluation']['scorable_days'] = 2
        rejects(lambda: calculate_metrics(invalid))
        invalid = deepcopy(r)
        invalid['folds'][0]['evaluation']['excluded'].pop()
        rejects(lambda: calculate_metrics(invalid))

    with it('rejects inconsistent actual label values and invalid evidence fingerprints'):
        r = result({DAYS[0]: (1, 2)})
        p = r['folds'][0]['evaluation']['predictions'][0]
        p['label']['value'] = 3
        rejects(lambda: calculate_metrics(r))
        p['label']['value'] = 2
        p['label']['evidence_sha256'] = 'not-a-digest'
        rejects(lambda: calculate_metrics(r))


with description('Paired comparison of experiments'):
    with it('compares common scored days instead of unrelated coverage and reports wins, losses and ties'):
        a = result({DAYS[0]: (10, 0), DAYS[1]: (2, 0), DAYS[2]: (3, 0), DAYS[3]: (100, 0)})
        b = result({DAYS[0]: (5, 0), DAYS[1]: (4, 0), DAYS[2]: (-3, 0), DAYS[4]: (0, 0)}, name='candidate')
        m = compare_results(a, b)
        assert m['common_dates'] == DAYS[:3] and m['common_scoring_coverage'] == .6
        assert m['reference_only_scored_days'] == m['candidate_only_scored_days'] == 1
        assert m['reference']['common_errors_eur_mwh']['mae'] == 5
        assert m['candidate']['common_errors_eur_mwh']['mae'] == 4
        assert m['candidate_minus_reference']['mae'] == -1
        assert isclose(m['mae_skill'], .2)
        assert m['candidate_wins'] == m['candidate_losses'] == m['ties'] == 1
        assert m['candidate_win_share'] == 1/3

    with it('reports no common scored days without inventing performance or skill'):
        a = result({DAYS[0]: (10, 0)})
        b = result({DAYS[1]: (0, 0)})
        m = compare_results(a, b)
        assert m['common_scored_days'] == 0 and m['neither_scored_days'] == 3
        assert m['mae_skill'] is None and m['candidate_win_share'] is None
        assert m['candidate_minus_reference']['mae'] is None

    with it('leaves relative MAE skill undefined for a perfect reference'):
        a = result({DAYS[0]: (0, 0)})
        b = result({DAYS[0]: (1, 0)})
        m = compare_results(a, b)
        assert m['mae_skill'] is None and m['candidate_minus_reference']['mae'] == 1

    with it('rejects different phases, policies, snapshots, plans and label selection bases'):
        a = result({DAYS[0]: (1, 2)})
        for key, value in (('policy', 'reconstructed'), ('snapshot_at', 'other'),
                           ('policy_version', 'other'), ('dataset_version', 'other'),
                           ('evaluation_label_basis', 'other')):
            b = deepcopy(a); b[key] = value
            rejects(lambda: compare_results(a, b))
        b = deepcopy(a); b['split_plan']['strategy'] = 'sliding'
        rejects(lambda: compare_results(a, b))
        rejects(lambda: compare_results(a, result({}, phase='test')))

    with it('rejects different revisions even when actual prices agree, and different actual prices'):
        a = result({DAYS[0]: (1, 2)})
        b = deepcopy(a)
        b['folds'][0]['evaluation']['predictions'][0]['label']['evidence_sha256'] = 'b'*64
        rejects(lambda: compare_results(a, b))
        rejects(lambda: compare_results(a, result({DAYS[0]: (1, 3)})))
        rejects(lambda: compare_results(a, result({DAYS[0]: (1, None)})))

    with it('permits a calendar feature ablation but rejects conflicting calendar metadata'):
        a = result({DAYS[0]: (1, 2)})
        b = deepcopy(a); b['calendar_metadata'] = {'version': '1'}
        assert compare_results(a, b)['common_scored_days'] == 1
        a['calendar_metadata'] = {'version': '2'}
        rejects(lambda: compare_results(a, b))

    with it('reads verified registered experiments through CLI without SQLite or retraining'):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            store = SQLiteStore(path/'source.sqlite3'); store.initialize()
            for i in range(-1, 9):
                day = START+i*DAY
                store.save([Observation(omie.SOURCE, omie.INDICATOR, 'ES', omie.UNIT,
                                        a, b, float(10+i), local_at(day, time.min))
                            for a, b in omie.delivery_intervals(day)])
            dataset = build_daily_dataset(store, START, END, snapshot_at=SNAPSHOT, policy='strict')
            registry = ExperimentRegistry(path/'experiments')
            class Persistence:
                def fit(self, samples): pass
                def predict(self, sample): return sample.features[FEATURE]
            class Alternative(Persistence):
                def predict(self, sample): return super().predict(sample)+1
            def run(name, factory):
                return run_experiment(store, dataset, PLAN, ModelSpec(name, (FEATURE,)), factory,
                                      registry=registry, model_version='1', parameters={},
                                      code_revision='local', code_dirty=True)['experiment_id']
            a, b = run('synthetic-a', Persistence), run('synthetic-b', Alternative)
            store.path.unlink()
            prefix = ['--db', str(path/'absent.sqlite3'), 'experiments', '--directory', str(registry.directory)]
            output = StringIO()
            with redirect_stdout(output):
                assert main(prefix+['metrics', a]) == 0
            m = json.loads(output.getvalue())
            assert m['experiment_id'] == a and m['overall']['errors_eur_mwh']['mae'] == 1
            output = StringIO()
            with redirect_stdout(output):
                assert main(prefix+['compare', a, b]) == 0
            m = json.loads(output.getvalue())
            assert m['reference_id'] == a and m['candidate_id'] == b
            assert m['mae_skill'] == 1 and m['candidate_wins'] == 5
            assert not (path/'absent.sqlite3').exists()
            # Report generation leaves immutable registry payloads unchanged.
            assert 'metrics' not in registry.get(a)['payload']['result']
