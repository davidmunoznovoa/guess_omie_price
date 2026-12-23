"""Command line interface for the forecasting data foundation."""
import argparse
import json
import logging
import os
import sqlite3
import time
from datetime import UTC, date, datetime, time as local_time
from importlib.metadata import version
from pathlib import Path

from guess_omie_price.backtesting.metrics import calculate_metrics, compare_results
from guess_omie_price.backtesting.registry import DEFAULT_DIRECTORY, ExperimentRegistry
from guess_omie_price.backtesting.engine import PHASES
from guess_omie_price.backtesting.splits import STRATEGIES, build_split_plan
from guess_omie_price.dataset.availability import POLICIES
from guess_omie_price.dataset.coverage import coverage_report
from guess_omie_price.dataset.daily import build_daily_dataset
from guess_omie_price.sources import esios, mibgas
from guess_omie_price.sources.calendar import calendar_features
from guess_omie_price.sources.http import HttpClient, SourceError
from guess_omie_price.sources.omie import (OmieSource, ZONES, daily_price, delivery_dates,
                                           stored_day, stored_entry_complete)
from guess_omie_price.storage.sqlite import SQLiteStore


def fetch_omie(store, start, end, refresh=False):
    inserted = skipped = downloaded = 0
    with HttpClient() as client:
        source = OmieSource(client)
        requests = 0
        for day in delivery_dates(start, end):
            entries = source.entries(day)
            cutoff = datetime.now(UTC)
            pending = [entry for entry in entries if refresh or
                       not stored_entry_complete(store, entry, cutoff)]
            if not pending:
                skipped += 1
                continue
            rows = []
            for entry in pending:
                if requests:
                    time.sleep(1)
                logging.info('Fetching OMIE %s (%s)', day, entry.filename)
                rows.extend(source.fetch_entry(entry))
                requests += 1
            # A day with several listed revisions is committed atomically.
            inserted += store.save(rows)
            downloaded += 1
    return {'downloaded_days': downloaded, 'skipped_days': skipped, 'inserted_versions': inserted}


def fetch_esios(store, start, end, refresh=False):
    inserted = skipped = downloaded = 0
    with HttpClient() as client:
        source = esios.EsiosSource(client, os.environ.get('ESIOS_TOKEN', ''))
        for day in delivery_dates(start, end):
            cutoff = datetime.now(UTC)
            if not refresh and all(esios.complete_day(esios.stored_day(store, day, indicator, cutoff), day, indicator)
                                   for indicator in esios.INDICATORS.values()):
                skipped += 1
                continue
            logging.info('Fetching ESIOS %s', day)
            inserted += store.save(source.fetch_day(day))
            downloaded += 1
    return {'downloaded_days': downloaded, 'skipped_days': skipped, 'inserted_versions': inserted}


def fetch_mibgas(store, start, end, refresh=False, cache_dir='data/mibgas', local_only=False):
    with HttpClient() as client:
        source = mibgas.MibgasSource(client, cache_dir, refresh=refresh, local_only=local_only)
        # Validate all workbooks before inserting any observations.
        rows = list(source.fetch(start, end))
        inserted = store.save(rows)
    return {'downloaded_years': source.downloaded_years, 'cached_years': source.cached_years,
            'observations': len(rows), 'inserted_versions': inserted}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='guess-omie-price')
    parser.add_argument('--version', action='version', version=version('guess-omie-price'))
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('GUESS_OMIE_DB', 'data/guess_omie_price.sqlite3')))
    parser.add_argument('--verbose', action='store_true')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init', help='Initialize the local database')
    commands.add_parser('status', help='Show stored observation series')
    coverage = commands.add_parser('coverage', help='Audit stored delivery coverage')
    coverage.add_argument('--from', dest='start', type=date.fromisoformat, required=True)
    coverage.add_argument('--to', dest='end', type=date.fromisoformat, required=True)
    dataset = commands.add_parser('dataset', help='Build a daily point-in-time dataset')
    dataset.add_argument('--from', dest='start', type=date.fromisoformat, required=True)
    dataset.add_argument('--to', dest='end', type=date.fromisoformat, required=True)
    dataset.add_argument('--policy', choices=POLICIES, default='strict')
    dataset.add_argument('--snapshot-at', type=datetime.fromisoformat,
                         help='Timezone-aware ISO timestamp (default: current UTC time)')
    dataset.add_argument('--cutoff', type=local_time.fromisoformat, default=local_time(12, 35),
                         help='Local prediction time on D-1 (default: 12:35)')
    dataset.add_argument('--market-features', action='store_true',
                         help='Include optional historical electricity-market features')
    dataset.add_argument('--energy-features', action='store_true',
                         help='Include optional energy fundamentals and gas-market features')
    dataset.add_argument('--calendar-features', action='store_true',
                         help='Include national calendar and cyclical seasonality features')
    detail = dataset.add_mutually_exclusive_group()
    detail.add_argument('--summary-only', action='store_true')
    detail.add_argument('--include-evidence', action='store_true')
    splits = commands.add_parser('splits', help='Plan chronological validation and a reserved test block')
    splits.add_argument('--from', dest='start', type=date.fromisoformat, required=True)
    splits.add_argument('--to', dest='end', type=date.fromisoformat, required=True)
    splits.add_argument('--test-from', dest='test_start', type=date.fromisoformat, required=True,
                        help='First delivery day of the reserved final test block')
    splits.add_argument('--strategy', choices=STRATEGIES, default='expanding')
    splits.add_argument('--train-days', type=int, default=365,
                        help='Minimum expanding or fixed sliding training days (default: 365)')
    splits.add_argument('--validation-days', type=int, default=28,
                        help='Validation block length in calendar days (default: 28)')
    splits.add_argument('--gap-days', type=int, default=0,
                        help='Calendar days excluded between training and evaluation')
    splits.add_argument('--cutoff', type=local_time.fromisoformat, default=local_time(12, 35),
                        help='Local prediction time on D-1 (default: 12:35)')
    experiments = commands.add_parser('experiments', help='Inspect registered backtesting experiments')
    experiments.add_argument('--directory', type=Path, default=DEFAULT_DIRECTORY)
    experiment_commands = experiments.add_subparsers(dest='experiment_command', required=True)
    experiment_list = experiment_commands.add_parser('list', help='List experiment summaries')
    experiment_list.add_argument('--phase', choices=PHASES)
    experiment_show = experiment_commands.add_parser('show', help='Read and verify a full experiment artifact')
    experiment_show.add_argument('experiment_id')
    experiment_metrics = experiment_commands.add_parser('metrics', help='Calculate metrics from a verified experiment')
    experiment_metrics.add_argument('experiment_id')
    experiment_compare = experiment_commands.add_parser('compare', help='Compare two experiments on common scored dates')
    experiment_compare.add_argument('reference_id')
    experiment_compare.add_argument('candidate_id')
    fetch = commands.add_parser('fetch', help='Download delivery dates inclusive')
    fetch.add_argument('source', choices=['omie', 'esios', 'mibgas'])
    fetch.add_argument('--from', dest='start', type=date.fromisoformat, required=True)
    fetch.add_argument('--to', dest='end', type=date.fromisoformat, required=True)
    fetch.add_argument('--refresh', action='store_true', help='Capture again even if a day is already complete')
    fetch.add_argument('--cache-dir', type=Path, default=Path('data/mibgas'))
    fetch.add_argument('--local-only', action='store_true', help='MIBGAS: use local Excel files only')
    calendar = commands.add_parser('calendar', help='Generate national calendar features')
    calendar.add_argument('--date', type=date.fromisoformat, required=True)
    calendar.add_argument('--country', choices=['ES', 'PT'], default='ES')
    price = commands.add_parser('price', help='Show OMIE daily arithmetic mean')
    price.add_argument('--date', type=date.fromisoformat, required=True)
    price.add_argument('--zone', choices=ZONES, default='ES')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    store = SQLiteStore(args.db)
    try:
        if args.command == 'calendar':
            print(json.dumps(calendar_features(args.date, args.country), indent=2))
        elif args.command == 'splits':
            result = build_split_plan(
                args.start, args.end, test_start=args.test_start,
                strategy=args.strategy, train_days=args.train_days,
                validation_days=args.validation_days, gap_days=args.gap_days,
                clock=args.cutoff)
            print(json.dumps(result.to_dict(), indent=2))
        elif args.command == 'experiments':
            registry = ExperimentRegistry(args.directory)
            if args.experiment_command == 'list':
                result = registry.list(phase=args.phase)
            elif args.experiment_command == 'show':
                result = registry.get(args.experiment_id)
            elif args.experiment_command == 'metrics':
                artifact = registry.get(args.experiment_id)
                result = {'experiment_id': artifact['experiment_id'],
                          **calculate_metrics(artifact['payload']['result'])}
            else:
                reference = registry.get(args.reference_id)
                candidate = registry.get(args.candidate_id)
                result = {'reference_id': reference['experiment_id'], 'candidate_id': candidate['experiment_id'],
                          **compare_results(reference['payload']['result'], candidate['payload']['result'])}
            print(json.dumps(result, indent=2, allow_nan=False))
        elif args.command == 'init':
            store.initialize()
            print(f'Database initialized: {store.path}')
        elif args.command == 'fetch':
            if args.start > args.end:
                parser.error('--from must not follow --to')
            store.initialize()
            if args.source == 'mibgas':
                result = fetch_mibgas(store, args.start, args.end, args.refresh, args.cache_dir, args.local_only)
            else:
                if args.local_only:
                    parser.error('--local-only is only supported for MIBGAS')
                fetch_source = fetch_omie if args.source == 'omie' else fetch_esios
                result = fetch_source(store, args.start, args.end, args.refresh)
            print(json.dumps(result, indent=2))
        else:
            if not store.path.is_file():
                parser.error('Database does not exist; run init first')
            store.initialize()
            if args.command == 'status':
                print(json.dumps(store.status(), indent=2))
            elif args.command == 'coverage':
                print(json.dumps(coverage_report(store, args.start, args.end), indent=2))
            elif args.command == 'dataset':
                result = build_daily_dataset(
                    store, args.start, args.end, policy=args.policy,
                    snapshot_at=args.snapshot_at if args.snapshot_at is not None else datetime.now(UTC),
                    clock=args.cutoff, include_market=args.market_features,
                    include_energy=args.energy_features, include_calendar=args.calendar_features)
                print(json.dumps(result.to_dict(summary_only=args.summary_only,
                                                include_evidence=args.include_evidence), indent=2))
            else:
                rows = stored_day(store, args.date, args.zone, datetime.now(UTC))
                value = daily_price(rows, args.date, args.zone)
                print(json.dumps({'date': args.date.isoformat(), 'zone': args.zone,
                                  'periods': len(rows), 'unit': 'EUR/MWh', 'price': round(value, 2)}, indent=2))
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        logging.error('Operation failed: %s', exc)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
