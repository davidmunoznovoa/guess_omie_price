#!/usr/bin/env python3
"""Read-only empirical audit for guess_omie_price PR #4, stage 2.8.2.

Run from the installed project's virtualenv. No acquisition or model fitting.
Uses a consistent temporary SQLite backup and the production version selector.
"""
import argparse
import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.dataset.availability import POLICIES, POLICY_VERSION, prediction_cutoff
from guess_omie_price.dataset.daily import feature_catalog
from guess_omie_price.dataset.selection import select_feature_versions
from guess_omie_price.sources import esios, mibgas, omie
from guess_omie_price.storage.sqlite import SQLiteStore

DAY = timedelta(days=1)
TZ = omie.MARKET_TZ


def intervals(source, day):
    if source == omie.SOURCE:
        return omie.delivery_intervals(day)
    if source == esios.SOURCE:
        return esios.hourly_intervals(day)
    if source == mibgas.SOURCE:
        return [mibgas.gas_interval(day)]
    raise ValueError(f'Unsupported source: {source}')


def key(obs):
    return obs.delivery_start, obs.delivery_end


def valid(obs, expected):
    return key(obs) in expected and (obs.source != esios.SOURCE or obs.value >= 0)


class SeriesVersions:
    """One series preloaded from a frozen DB; implements the selector's read API."""
    def __init__(self, store, spec, start, end, snapshot):
        self.identity = spec.source, spec.indicator, spec.zone, spec.unit
        self.snapshot = snapshot
        first = intervals(spec.source, start)[0][0]
        last = intervals(spec.source, end)[-1][1]
        self.by_day = defaultdict(list)
        for obs in store.versions(*self.identity, delivery_from=first,
                                  delivery_to=last, snapshot_at=snapshot):
            self.by_day[obs.delivery_start.astimezone(TZ).date()].append(obs)

    def versions(self, *identity, delivery_from, delivery_to, snapshot_at):
        if identity != self.identity or snapshot_at != self.snapshot:
            raise ValueError('Unexpected series or snapshot in audit cache')
        day = delivery_from.astimezone(TZ).date()
        return [obs for obs in self.by_day.get(day, ())
                if obs.delivery_start >= delivery_from and obs.delivery_end <= delivery_to]

    def select(self, day, prediction_day, policy, clock):
        expected = intervals(self.identity[0], day)
        return select_feature_versions(
            self, *self.identity, delivery_day=prediction_day,
            delivery_from=expected[0][0], delivery_to=expected[-1][1],
            snapshot_at=self.snapshot, policy=policy, clock=clock)


def source_metadata(cache, spec, history_days, clock):
    counts = Counter()
    details = []
    histogram = Counter()
    for day in history_days:
        expected = set(intervals(spec.source, day))
        rows = [obs for obs in cache.by_day.get(day, ()) if valid(obs, expected)]
        if not rows:
            continue
        counts['observed_days'] += 1
        counts['stored_versions'] += len(rows)
        counts['versions_with_publication'] += sum(o.published_at is not None for o in rows)
        latest = {}
        for obs in rows:
            if key(obs) not in latest or (obs.source_revision or 0, obs.available_at) > (
                    latest[key(obs)].source_revision or 0, latest[key(obs)].available_at):
                latest[key(obs)] = obs
        counts['observed_intervals'] += len(latest)
        counts['complete_observed_days'] += len(latest) == len(expected)
        if spec.source == omie.SOURCE:
            revisions = sorted({o.source_revision for o in rows if o.source_revision is not None})
            tagged = {key(o) for o in rows if o.source_revision is not None}
            counts['legacy_only_intervals'] += len(latest.keys() - tagged)
            counts['days_with_legacy_only_intervals'] += bool(latest.keys() - tagged)
            counts['days_with_multiple_known_revisions'] += len(revisions) > 1
            counts['days_with_revision_above_1'] += any(n > 1 for n in revisions)
            counts['days_with_no_known_revision'] += not revisions
            modified = sorted({o.source_catalog_modified_at for o in rows if o.source_catalog_modified_at})
            dates = []
            malformed = False
            for raw in modified:
                try:
                    dt = datetime.fromisoformat(raw)
                    if dt.tzinfo is not None:
                        raise ValueError('Unexpected timezone')
                    dates.append(dt.date())
                except ValueError:
                    malformed = True
            counts['days_with_invalid_catalog_timestamp'] += malformed
            counts['days_with_tagged_missing_catalog_timestamp'] += any(
                o.source_revision is not None and not o.source_catalog_modified_at for o in rows)
            late = any(d >= day for d in dates)
            counts['days_with_catalog_modification_on_or_after_delivery'] += late
            if late or any(n > 1 for n in revisions) or malformed:
                details.append({'date': day.isoformat(), 'revisions': revisions,
                                'catalog_modified_at': modified,
                                'legacy_only_intervals': len(latest.keys() - tagged)})
        elif spec.source == esios.SOURCE:
            # Current stored version of each interval, not all recaptures.
            updates = {o.source_updated_at for o in latest.values()}
            counts['days_missing_update_metadata'] += None in updates
            counts['days_with_multiple_update_timestamps'] += len(updates - {None}) > 1
            counts['days_with_update_after_retrieval'] += any(
                o.source_updated_at is not None and o.source_updated_at > o.retrieved_at
                for o in latest.values())
            real_updates = sorted(updates - {None})
            cutoff = prediction_cutoff(day, clock)
            previous = day - DAY
            categories = set()
            for stamp in real_updates:
                local = stamp.astimezone(TZ)
                if local.date() != previous:
                    categories.add('wrong_update_day')
                elif stamp > cutoff:
                    categories.add('after_prediction_cutoff')
                else:
                    categories.add('previous_day_by_cutoff')
                if local.date() == previous:
                    histogram[local.strftime('%H:%M')] += 1
            if None in updates:
                categories.add('missing_update_timestamp')
            if 'wrong_update_day' in categories:
                counts['days_with_wrong_update_day'] += 1
            if 'after_prediction_cutoff' in categories:
                counts['days_with_update_after_cutoff'] += 1
            if categories == {'previous_day_by_cutoff'}:
                counts['days_all_update_timestamps_previous_day_by_cutoff'] += 1
            if categories != {'previous_day_by_cutoff'} or len(real_updates) > 1:
                details.append({'date': day.isoformat(), 'categories': sorted(categories),
                                'updates_local': [s.astimezone(TZ).isoformat() for s in real_updates]})
    return {'counts': dict(counts), 'details': details,
            **({'previous_day_update_minute_histogram': dict(sorted(histogram.items()))}
               if spec.source == esios.SOURCE else {})}


def audit_series(cache, spec, days, clock):
    counts = {p: Counter() for p in POLICIES}
    rules = {p: Counter() for p in POLICIES}
    complete = {p: set() for p in POLICIES}
    observed_complete = set()
    blocked = {p: [] for p in POLICIES}
    older = []
    for prediction_day in days:
        day = prediction_day + timedelta(days=spec.delivery_offset)
        expected = set(intervals(spec.source, day))
        rows = [o for o in cache.by_day.get(day, ()) if valid(o, expected)]
        observed = {key(o) for o in rows}
        if observed == expected:
            observed_complete.add(prediction_day)
        latest_rev = {}
        if spec.source == omie.SOURCE:
            for obs in rows:
                latest_rev[key(obs)] = max(latest_rev.get(key(obs), 0), obs.source_revision or 0)
        for policy in POLICIES:
            c = counts[policy]
            selected = cache.select(day, prediction_day, policy, clock)
            good = [s for s in selected if valid(s.observation, expected)]
            eligible = {key(s.observation) for s in good}
            c['expected_intervals'] += len(expected)
            c['stored_intervals'] += len(observed)
            c['eligible_intervals'] += len(eligible)
            c['not_stored_intervals'] += len(expected - observed)
            c['stored_but_ineligible_intervals'] += len(observed - eligible)
            c['selected_unexpected_intervals'] += len(selected) - len(good)
            c['reconstructed_intervals'] += sum(s.availability.reconstructed for s in good)
            rules[policy].update(s.availability.rule for s in good)
            if eligible == expected and len(selected) == len(expected):
                complete[policy].add(prediction_day)
            elif observed == expected:
                blocked[policy].append(prediction_day.isoformat())
            if spec.source == omie.SOURCE and policy == 'reconstructed':
                downgraded = [s for s in good if (s.observation.source_revision or 0) < latest_rev[key(s.observation)]]
                if downgraded:
                    older.append({'prediction_date': prediction_day.isoformat(),
                                  'delivery_date': day.isoformat(), 'intervals': len(downgraded)})
    return ({'feature': spec.name, 'source': spec.source, 'indicator': spec.indicator,
             'zone': spec.zone, 'required': spec.required, 'delivery_offset': spec.delivery_offset,
             'stored_complete_days': len(observed_complete),
             'policies': {p: {**counts[p], 'eligible_complete_days': len(complete[p]),
                              'stored_complete_but_ineligible_days': len(blocked[p]),
                              'stored_complete_but_ineligible_dates': blocked[p],
                              'selected_rules': dict(rules[p])} for p in POLICIES},
             **({'older_revision_selected_dates_reconstructed': older} if spec.source == omie.SOURCE else {})},
            complete, observed_complete)


def audit_labels(cache, plan, clock):
    result = []
    for fold in (plan.validation[0], plan.test):
        dates = list(omie.delivery_dates(fold.train.start, fold.train.end))
        report = {'fold': fold.id, 'fit_cutoff': fold.fit_cutoff.isoformat(),
                  'nominal_training_days': len(dates), 'policies': {}}
        for policy in POLICIES:
            counts = Counter()
            for day in dates:
                expected = set(omie.delivery_intervals(day))
                observed = {key(o) for o in cache.by_day.get(day, ()) if valid(o, expected)}
                selected = cache.select(day, fold.evaluation.start, policy, clock)
                complete = omie.complete_day([s.observation for s in selected], day, 'ES')
                counts['stored_complete_days'] += observed == expected
                counts['eligible_label_days'] += complete
                counts['stored_complete_but_ineligible_days'] += observed == expected and not complete
                counts['eligible_labels_using_reconstruction'] += complete and any(s.availability.reconstructed for s in selected)
            report['policies'][policy] = dict(counts)
        result.append(report)
    return result


def audit(store, args, snapshot):
    history_days = list(omie.delivery_dates(args.start, args.end))
    days = list(omie.delivery_dates(args.prediction_start, args.end))
    plan = build_split_plan(args.prediction_start, args.end, test_start=args.test_start,
                            train_days=args.train_days, validation_days=args.validation_days,
                            clock=args.cutoff)
    required = {p: set(days) for p in POLICIES}
    stored_required = set(days)
    series = []
    metadata = []
    labels = None
    for spec in feature_catalog():
        # Include the complete source history plus any day needed before it.
        first = min(args.start, args.prediction_start + timedelta(days=spec.delivery_offset))
        cache = SeriesVersions(store, spec, first, args.end, snapshot)
        report, eligible, stored = audit_series(cache, spec, days, args.cutoff)
        series.append(report)
        metadata.append({'feature': spec.name, 'source': spec.source, 'indicator': spec.indicator,
                         'zone': spec.zone, **source_metadata(cache, spec, history_days, args.cutoff)})
        if spec.required:
            stored_required &= stored
            for policy in POLICIES:
                required[policy] &= eligible[policy]
        if spec.source == omie.SOURCE and spec.zone == 'ES':
            labels = audit_labels(cache, plan, args.cutoff)
    summary = {'prediction_days': len(days), 'all_required_inputs_stored_days': len(stored_required),
               'all_required_inputs_eligible_days': {p: len(required[p]) for p in POLICIES},
               'all_required_stored_but_not_eligible_days': {p: len(stored_required - required[p]) for p in POLICIES},
               'by_year': {str(y): {'prediction_days': sum(d.year == y for d in days),
                                    'stored': sum(d.year == y for d in stored_required),
                                    **{p: sum(d.year == y for d in required[p]) for p in POLICIES}}
                           for y in sorted({d.year for d in days})}}
    return {'audit_version': '1', 'policy_version': POLICY_VERSION, 'snapshot_at': snapshot.isoformat(),
            'source_history': {'from': args.start.isoformat(), 'to': args.end.isoformat()},
            'prediction_range': {'from': args.prediction_start.isoformat(), 'to': args.end.isoformat()},
            'cutoff_local': args.cutoff.isoformat(), 'timezone': str(TZ),
            'summary': summary, 'series': series, 'source_metadata': metadata,
            'training_label_checks': labels,
            'notes': ['Coverage of the 21 base inputs only; no derived variables or model fitting.',
                      'Reconstructed eligibility is conditional on policy assumptions, not publication evidence.',
                      'ESIOS update histogram counts distinct timestamps per indicator and delivery day in latest stored intervals.',
                      'OMIE catalog modification dates are not verified publication timestamps.',
                      'All counts apply to a coherent SQLite backup made during acquisition.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('GUESS_OMIE_DB', 'data/guess_omie_price.sqlite3')))
    parser.add_argument('--from', dest='start', type=date.fromisoformat, default=date(2023, 1, 4))
    parser.add_argument('--to', dest='end', type=date.fromisoformat, default=date(2026, 12, 21))
    parser.add_argument('--prediction-from', dest='prediction_start', type=date.fromisoformat, default=date(2023, 1, 18))
    parser.add_argument('--test-from', dest='test_start', type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument('--train-days', type=int, default=365)
    parser.add_argument('--validation-days', type=int, default=28)
    parser.add_argument('--cutoff', type=time.fromisoformat, default=time(12, 35))
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error('Database file does not exist')
    if not args.start <= args.prediction_start <= args.end:
        parser.error('Invalid history or prediction range')
    with TemporaryDirectory(prefix='guess-omie-temporal-audit-') as directory:
        copy = Path(directory) / 'snapshot.sqlite3'
        with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as source:
            with closing(sqlite3.connect(copy)) as dest:
                source.backup(dest, pages=512, sleep=0.1)
        snapshot = datetime.now(UTC)
        if snapshot < prediction_cutoff(args.end, args.cutoff):
            parser.error('Snapshot precedes last prediction cutoff')
        with closing(sqlite3.connect(copy)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] != 3:
                parser.error('Expected SQLite schema 3')
        print(json.dumps(audit(SQLiteStore(copy), args, snapshot), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
