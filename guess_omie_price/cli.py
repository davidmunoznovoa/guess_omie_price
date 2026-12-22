"""Minimal command line interface; source commands arrive with adapters."""
import argparse
import json
import logging
import os
import sqlite3
from importlib.metadata import version
from pathlib import Path

from guess_omie_price.storage.sqlite import SQLiteStore


def main(argv=None):
    parser = argparse.ArgumentParser(prog="guess-omie-price")
    parser.add_argument("--version", action="version", version=version("guess-omie-price"))
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("GUESS_OMIE_DB", "data/guess_omie_price.sqlite3")))
    parser.add_argument("--verbose", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Initialize the local database")
    commands.add_parser("status", help="Show stored observation series")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    store = SQLiteStore(args.db)
    try:
        if args.command == "init":
            store.initialize()
            print(f"Database initialized: {store.path}")
        else:
            if not store.path.is_file():
                parser.error("Database does not exist; run init first")
            store.initialize()
            print(json.dumps(store.status(), indent=2))
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        logging.error("Database operation failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
