"""Deterministic calendar-based validation folds and a reserved test block."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from guess_omie_price.dataset.availability import prediction_cutoff

SPLIT_PLAN_VERSION = '1'
STRATEGIES = ('expanding', 'sliding')
DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class DateRange:
    """Inclusive delivery dates, irrespective of data coverage."""
    start: date
    end: date

    def __post_init__(self):
        if self.start > self.end:
            raise ValueError('Range start must not follow end')

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def to_dict(self):
        return {'from': self.start.isoformat(), 'to': self.end.isoformat(),
                'days': self.days}


@dataclass(frozen=True, slots=True)
class Fold:
    id: str
    role: str
    train: DateRange
    evaluation: DateRange
    gap: DateRange | None
    fit_cutoff: datetime

    def to_dict(self):
        return {'id': self.id, 'role': self.role, 'train': self.train.to_dict(),
                'evaluation': self.evaluation.to_dict(),
                'gap': self.gap.to_dict() if self.gap is not None else None,
                'fit_cutoff': self.fit_cutoff.isoformat()}


@dataclass(frozen=True, slots=True)
class SplitPlan:
    corpus: DateRange
    strategy: str
    train_days: int
    validation_days: int
    gap_days: int
    clock: time
    validation: tuple[Fold, ...]
    test: Fold

    def to_dict(self):
        return {
            'split_plan_version': SPLIT_PLAN_VERSION,
            'corpus': self.corpus.to_dict(),
            'strategy': self.strategy,
            'train_days': self.train_days,
            'validation_days': self.validation_days,
            'gap_days': self.gap_days,
            'cutoff_local': self.clock.isoformat(),
            'timezone': 'Europe/Madrid',
            'fit_schedule': 'once_per_fold',
            'validation_folds': len(self.validation),
            'validation_evaluation_days': sum(f.evaluation.days for f in self.validation),
            'test_evaluation_days': self.test.evaluation.days,
            'validation': [f.to_dict() for f in self.validation],
            'test': self.test.to_dict(),
        }


def build_split_plan(start: date, end: date, *, test_start: date,
                     train_days: int = 365, validation_days: int = 28,
                     strategy: str = 'expanding', gap_days: int = 0,
                     clock: time = time(12, 35)) -> SplitPlan:
    """Reserve test_start..end, then tile the preceding validation period.

    train_days is the minimum nominal training length for expanding windows
    and the exact nominal length for sliding windows. The last validation
    block may be shorter. The model may fit once at the first prediction
    cutoff of each fold; each evaluation row retains its own D-1 cutoff.
    No labels or features are selected here. The engine must check their
    eligibility and data quality; calendar lengths are not sample counts.
    """
    corpus = DateRange(start, end)
    if not start < test_start <= end:
        raise ValueError('Test start must follow corpus start and not exceed corpus end')
    if strategy not in STRATEGIES:
        raise ValueError(f'Unsupported split strategy: {strategy}')
    for name, value, minimum in (('train_days', train_days, 1),
                                 ('validation_days', validation_days, 1),
                                 ('gap_days', gap_days, 0)):
        if type(value) is not int or value < minimum:
            raise ValueError(f'{name} must be an integer >= {minimum}')
    # Check before date arithmetic; at least one pre-test validation day.
    if train_days + gap_days >= (test_start - start).days:
        raise ValueError('Insufficient pre-test dates for training, gap and validation')
    first_validation = start + timedelta(days=train_days + gap_days)
    prediction_cutoff(first_validation, clock)  # validate the common local clock

    def make_fold(role, number, first, last):
        train_end = first - timedelta(days=gap_days + 1)
        train_start = (start if strategy == 'expanding' else
                       train_end - timedelta(days=train_days - 1))
        gap = DateRange(train_end + DAY, first - DAY) if gap_days else None
        return Fold(f'{role}-{number:03d}', role, DateRange(train_start, train_end),
                    DateRange(first, last), gap, prediction_cutoff(first, clock))

    folds = []
    first = first_validation
    while first < test_start:
        length = min(validation_days, (test_start - first).days)
        last = first + timedelta(days=length - 1)
        folds.append(make_fold('validation', len(folds) + 1, first, last))
        first = last + DAY
    test = make_fold('test', 1, test_start, end)
    return SplitPlan(corpus, strategy, train_days, validation_days, gap_days,
                     clock, tuple(folds), test)
