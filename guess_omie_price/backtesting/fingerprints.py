"""Deterministic JSON fingerprints for experiment provenance (not signatures)."""
import hashlib
import json
from dataclasses import fields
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


def _flat_record(value):
    # Observation, Availability and Quality have only scalar fields. Their
    # frozen instances need no recursive copy before canonical serialization.
    return {field.name: getattr(value, field.name) for field in fields(value)}


def _object_bytes(items):
    """Compose a canonical JSON object from already encoded values."""
    return b'{' + b','.join(canonical_json(key) + b':' + items[key]
                             for key in sorted(items)) + b'}'


def input_row_fingerprint(row, feature_names):
    """Hash exactly the legacy asdict payload, reusing shared evidence bytes.

    Scope the identity cache to one row: its immutable selected observations
    remain alive throughout this call, so object IDs cannot be recycled.
    Do not cache by dataclass equality (e.g. -0.0 == 0.0 in Python but not
    in canonical JSON). Each occurrence still contributes its full bytes.
    """
    evidence = {}
    features = {}
    for name in feature_names:
        feature = row.features[name]
        selected = []
        for item in feature.selected:
            key = id(item)
            if key not in evidence:
                evidence[key] = canonical_json({
                    'observation': _flat_record(item.observation),
                    'availability': _flat_record(item.availability),
                })
            selected.append(evidence[key])
        features[name] = _object_bytes({
            'value': canonical_json(feature.value),
            'quality': canonical_json(_flat_record(feature.quality)),
            'selected': b'[' + b','.join(selected) + b']',
        })
    payload = _object_bytes({
        'date': canonical_json(row.day),
        'cutoff': canonical_json(row.cutoff),
        'features': _object_bytes(features),
    })
    return hashlib.sha256(payload).hexdigest()
