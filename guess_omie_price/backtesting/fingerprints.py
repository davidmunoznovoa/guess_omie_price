"""Deterministic JSON fingerprints for experiment provenance (not signatures)."""
import hashlib
import json
from datetime import date, datetime, time


def _encode(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    raise TypeError(f'Unsupported fingerprint value: {type(value).__name__}')


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False, default=_encode).encode('utf-8')


def fingerprint(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()
