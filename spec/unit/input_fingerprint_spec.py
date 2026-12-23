from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from unittest.mock import patch

from mamba import description, it

from guess_omie_price.backtesting.fingerprints import fingerprint, input_row_fingerprint
from guess_omie_price.dataset.availability import Availability, prediction_cutoff
from guess_omie_price.dataset.daily import DailyRow, FeatureValue, Quality, TargetValue
from guess_omie_price.dataset.selection import SelectedObservation
from guess_omie_price.sources.base import Observation
from guess_omie_price.sources import omie

DAY = date(2025, 10, 26)
CAPTURE = datetime(2026, 1, 1, tzinfo=UTC)


def legacy(row, names):
    return fingerprint({'date': row.day, 'cutoff': row.cutoff,
                        'features': {name: asdict(row.features[name]) for name in names}})


def row_fixture():
    intervals = omie.delivery_intervals(DAY)
    selected = tuple(SelectedObservation(
        Observation('OMIE', 'day_ahead_price', 'ES', 'EUR/MWh', start, end,
                    -0.0 if i == 0 else float(i), CAPTURE, source_revision=2,
                    source_filename='marginalpdbc_20251026.2',
                    source_catalog_modified_at='2025-10-25T14:00:00'),
        Availability(intervals[0][0], 'reconstrucción', True))
        for i, (start, end) in enumerate(intervals))
    return DailyRow(DAY, prediction_cutoff(DAY), {
        'z': FeatureValue(0.0, Quality(100, 100, 0, 100), selected),
        'á': FeatureValue(-0.0, Quality(100, 100, 0, 100), selected),
        'partial': FeatureValue(None, Quality(100, 1, 0, 1), selected[:1]),
        'empty': FeatureValue(None, Quality(1, 0, 0), ()),
        'calendar': FeatureValue(25, Quality(0, 0, 0), ()),
    }, TargetValue(None, Quality(100, 0, 0), ()), (), ())


with description('Canonical input fingerprint optimization'):
    with it('matches legacy hashes for shared, partial, missing and deterministic features'):
        row = row_fixture()
        for names in (tuple(row.features), ('z',), ('partial', 'empty'), ('calendar',), ()):
            assert input_row_fingerprint(row, names) == legacy(row, names)
            assert input_row_fingerprint(row, tuple(reversed(names))) == legacy(row, names)

    with it('preserves distinct bytes for equal Python numeric values and evidence order'):
        row = row_fixture()
        feature = row.features['z']
        negative = feature.selected[0]
        positive = replace(negative, observation=replace(negative.observation, value=0.0))
        integer = replace(negative, observation=replace(negative.observation, value=0))
        assert negative == positive == integer
        mixed = replace(feature, selected=(negative, positive, integer, negative))
        changed = replace(row, features={'mixed': mixed})
        assert input_row_fingerprint(changed, ('mixed',)) == legacy(changed, ('mixed',))
        reordered = replace(changed, features={'mixed': replace(mixed, selected=(positive, negative, integer, negative))})
        assert input_row_fingerprint(reordered, ('mixed',)) == legacy(reordered, ('mixed',))
        assert input_row_fingerprint(reordered, ('mixed',)) != input_row_fingerprint(changed, ('mixed',))

    with it('encodes shared immutable evidence once per row without omitting repetitions'):
        row = row_fixture()
        from guess_omie_price.backtesting import fingerprints
        original = fingerprints.canonical_json
        encoded = []
        def count(value):
            if isinstance(value, dict) and set(value) == {'observation', 'availability'}:
                encoded.append(value)
            return original(value)
        with patch.object(fingerprints, 'canonical_json', side_effect=count):
            result = input_row_fingerprint(row, ('z', 'á', 'partial'))
        assert len(encoded) == 100
        assert result == legacy(row, ('z', 'á', 'partial'))

    with it('retains strict and reconstructed evidence differences and excludes unrelated columns'):
        row = row_fixture()
        feature = row.features['z']
        item = feature.selected[0]
        strict = replace(item, availability=Availability(item.availability.effective_at, 'verified-publication', False),
                         observation=replace(item.observation, published_at=item.availability.effective_at))
        changed = replace(row, features={**row.features, 'z': replace(feature, selected=(strict, *feature.selected[1:]))})
        assert input_row_fingerprint(changed, ('z',)) == legacy(changed, ('z',))
        assert input_row_fingerprint(changed, ('z',)) != input_row_fingerprint(row, ('z',))
        assert input_row_fingerprint(changed, ('á',)) == input_row_fingerprint(row, ('á',))
