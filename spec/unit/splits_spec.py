import json
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from mamba import description, it

from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.cli import main
from guess_omie_price.dataset.availability import prediction_cutoff

START = date(2024, 1, 1)
END = date(2024, 1, 31)
TEST = date(2024, 1, 23)


def plan(**kwargs):
    return build_split_plan(**{
        'start': START, 'end': END, 'test_start': TEST,
        'train_days': 10, 'validation_days': 5, **kwargs})


def days_of(interval):
    return [interval.start + timedelta(days=i) for i in range(interval.days)]


def invalid(**kwargs):
    try:
        plan(**kwargs)
    except ValueError:
        return
    raise AssertionError(f'Unexpected valid plan: {kwargs}')


with description('Chronological split planning'):
    with it('tiles the validation period in consecutive non-overlapping blocks'):
        p = plan()
        assert len(p.validation) == 3
        assert [f.evaluation.days for f in p.validation] == [5, 5, 2]
        observed = [d for f in p.validation for d in days_of(f.evaluation)]
        assert observed == [date(2024, 1, 11) + timedelta(days=i) for i in range(12)]
        assert p.test.evaluation.start == TEST and p.test.evaluation.end == END

    with it('expands training from a common first date'):
        p = plan()
        folds = (*p.validation, p.test)
        assert [f.train.days for f in folds] == [10, 15, 20, 22]
        assert all(f.train.start == START for f in folds)
        assert all(f.train.end + timedelta(days=1) == f.evaluation.start for f in folds)
        assert all(f.gap is None for f in folds)

    with it('slides an exact nominal calendar training window'):
        p = plan(strategy='sliding')
        folds = (*p.validation, p.test)
        assert [f.train.start.day for f in folds] == [1, 6, 11, 13]
        assert all(f.train.days == 10 for f in folds)
        assert all(f.train.end < f.evaluation.start for f in folds)

    with it('keeps test delivery dates out of every training and validation range'):
        for strategy in ('expanding', 'sliding'):
            p = plan(strategy=strategy)
            reserved = set(days_of(p.test.evaluation))
            for f in p.validation:
                assert not reserved.intersection(days_of(f.train))
                assert not reserved.intersection(days_of(f.evaluation))
                assert f.role == 'validation'
            assert not reserved.intersection(days_of(p.test.train))
            assert p.test.role == 'test'

    with it('applies a gap at every boundary including the final test fold'):
        p = plan(gap_days=2)
        assert p.validation[0].evaluation.start == date(2024, 1, 13)
        assert p.validation[0].train.end == date(2024, 1, 10)
        assert p.validation[0].gap.start == date(2024, 1, 11)
        assert p.test.train.end == date(2024, 1, 20)
        for f in (*p.validation, p.test):
            assert f.gap.days == 2
            assert f.gap.start == f.train.end + timedelta(days=1)
            assert f.gap.end + timedelta(days=1) == f.evaluation.start
            assert f.fit_cutoff == prediction_cutoff(f.evaluation.start)

    with it('allows one validation date and one test date without empty folds'):
        p = plan(test_start=date(2024, 1, 12), end=date(2024, 1, 12))
        assert len(p.validation) == 1
        assert p.validation[0].evaluation.days == p.test.evaluation.days == 1

    with it('uses the local D-1 cutoff across the spring DST transition'):
        p = plan(start=date(2024, 3, 29), end=date(2024, 4, 3),
                 test_start=date(2024, 4, 2), train_days=1, validation_days=1)
        assert [f.fit_cutoff for f in p.validation] == [
            datetime(2024, 3, 29, 11, 35, tzinfo=UTC),
            datetime(2024, 3, 30, 11, 35, tzinfo=UTC),
            datetime(2024, 3, 31, 10, 35, tzinfo=UTC)]
        assert p.test.fit_cutoff == datetime(2024, 4, 1, 10, 35, tzinfo=UTC)

    with it('preserves leap day and uses custom cutoff without changing date ranges'):
        p = plan(start=date(2024, 2, 27), end=date(2024, 3, 2),
                 test_start=date(2024, 3, 1), train_days=1, validation_days=5,
                 clock=time(11, 30))
        assert days_of(p.validation[0].evaluation) == [date(2024, 2, 28), date(2024, 2, 29)]
        assert p.test.fit_cutoff == datetime(2024, 2, 29, 10, 30, tzinfo=UTC)
        assert p.to_dict()['cutoff_local'] == '11:30:00'

    with it('rejects invalid ranges and configurations rather than silently dropping folds'):
        for kwargs in ({'end': START - timedelta(days=1)}, {'test_start': START},
                       {'test_start': END + timedelta(days=1)}, {'train_days': 22},
                       {'gap_days': 12}, {'train_days': 0}, {'validation_days': 0},
                       {'gap_days': -1}, {'strategy': 'random'}, {'train_days': True},
                       {'validation_days': 1.5}, {'clock': time(12, 40)},
                       {'clock': time(11, tzinfo=UTC)}):
            invalid(**kwargs)

    with it('serializes a deterministic versioned plan with counts and unique fold IDs'):
        p = plan()
        d = p.to_dict()
        assert d == plan().to_dict()
        assert json.loads(json.dumps(d)) == d
        assert d['split_plan_version'] == '1'
        assert d['fit_schedule'] == 'once_per_fold'
        assert d['validation_folds'] == 3
        assert d['validation_evaluation_days'] == 12
        assert d['test_evaluation_days'] == 9
        assert len({f.id for f in (*p.validation, p.test)}) == 4

    with it('exposes plans through the CLI without creating or requiring a database'):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'absent.sqlite3'
            out = StringIO()
            with redirect_stdout(out):
                status = main(['--db', str(db), 'splits', '--from', START.isoformat(),
                               '--to', END.isoformat(), '--test-from', TEST.isoformat(),
                               '--train-days', '10', '--validation-days', '5',
                               '--strategy', 'sliding', '--gap-days', '2'])
            assert status == 0 and not db.exists()
            assert json.loads(out.getvalue()) == plan(strategy='sliding', gap_days=2).to_dict()

    with it('returns a CLI failure for a plan without validation dates'):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'absent.sqlite3'
            out = StringIO()
            with redirect_stdout(out):
                status = main(['--db', str(db), 'splits', '--from', START.isoformat(),
                               '--to', END.isoformat(), '--test-from', TEST.isoformat(),
                               '--train-days', '22'])
            assert status == 1 and not db.exists() and out.getvalue() == ''
