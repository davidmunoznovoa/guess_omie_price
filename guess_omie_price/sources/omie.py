"""OMIE public day-ahead prices (MARGINALPDBC)."""
import logging
import re

from dataclasses import dataclass, replace
from html.parser import HTMLParser
from datetime import UTC, date, datetime, time, timedelta
from math import isfinite
from statistics import mean
from zoneinfo import ZoneInfo

from guess_omie_price.sources.base import DataSource, Observation
from guess_omie_price.sources.http import HttpClient, SourceError

SOURCE = 'OMIE'
INDICATOR = 'day_ahead_price'
UNIT = 'EUR/MWh'
ZONES = ('PT', 'ES')
MARKET_TZ = ZoneInfo('Europe/Madrid')
QUARTER_HOUR_START = date(2025, 10, 1)
DOWNLOAD_URL = 'https://www.omie.es/es/file-download'
CATALOG_URL = 'https://www.omie.es/es/file-access-list'
CATALOG_PARAMS = {'dir': 'Precios horarios del mercado diario en España ',
                  'parents[0]': '/ ', 'parents[1]': 'Mercado Diario ',
                  'parents[2]': '1. Precios ', 'realdir': 'marginalpdbc'}
logger = logging.getLogger(__name__)


def delivery_intervals(day):
    """Return the market day's consecutive half-open intervals in UTC."""
    start = datetime.combine(day, time.min, MARKET_TZ).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, MARKET_TZ).astimezone(UTC)
    step = timedelta(minutes=15 if day >= QUARTER_HOUR_START else 60)
    return [(start + i * step, start + (i + 1) * step)
            for i in range((end - start) // step)]


def delivery_dates(start, end):
    if start > end:
        raise ValueError('Start date must not follow end date')
    for i in range((end - start).days + 1):
        yield start + timedelta(days=i)


def parse_marginalpdbc(content: bytes, day: date, retrieved_at: datetime) -> list[Observation]:
    """Validate the entire file before returning any observations."""
    lines = content.decode('latin-1').splitlines()
    if not lines or lines[0].strip() != 'MARGINALPDBC;' or lines[-1].strip() not in ('*', '*;'):
        raise SourceError(f'Invalid MARGINALPDBC header or footer for {day}')
    intervals = delivery_intervals(day)
    if len(lines) - 2 != len(intervals):
        raise SourceError(f'{day}: expected {len(intervals)} periods, got {len(lines) - 2}')
    result = []
    for period, (line, (start, end)) in enumerate(zip(lines[1:-1], intervals, strict=True), 1):
        try:
            year, month, day_number, number, pt, es, trailing = line.strip().split(';')
            if trailing or date(int(year), int(month), int(day_number)) != day or int(number) != period:
                raise ValueError('Unexpected date or period')
            prices = (float(pt), float(es))
            if not all(isfinite(price) for price in prices):
                raise ValueError('Non-finite price')
        except ValueError as exc:
            raise SourceError(f'{day}: invalid MARGINALPDBC row for period {period}') from exc
        for zone, price in zip(ZONES, prices, strict=True):
            result.append(Observation(SOURCE, INDICATOR, zone, UNIT, start, end, price, retrieved_at))
    return result


def complete_day(observations, day, zone):
    rows = list(observations)
    expected = set(delivery_intervals(day))
    return (len(rows) == len(expected)
            and all((r.source, r.indicator, r.zone, r.unit) == (SOURCE, INDICATOR, zone, UNIT) for r in rows)
            and {(r.delivery_start, r.delivery_end) for r in rows} == expected)


def daily_price(observations, day, zone):
    """Arithmetic mean for a complete day of equally long delivery periods."""
    rows = list(observations)
    if not complete_day(rows, day, zone):
        raise ValueError(f'Incomplete or inconsistent OMIE series for {day} ({zone})')
    return mean(row.value for row in rows)


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    day: date
    revision: int
    filename: str
    modified: str


_FILENAME = re.compile(r'(?<![\w.-])marginalpdbc_(\d{8})\.([1-9]\d*)(?![\w.-])')
_MODIFIED = re.compile(r'\b\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2}\b')


class _CatalogParser(HTMLParser):
    """Associate metadata within the same HTML table row, never across rows."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.parts = []

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'tr' and self.parts is not None:
            self.rows.append(' '.join(self.parts))
            self.parts = None


def parse_catalog(html):
    """Index all listed revisions; a changed or empty listing fails closed."""
    parser = _CatalogParser()
    parser.feed(html)
    parser.close()
    entries = {}
    for row in parser.rows:
        names = {m.group(0): m.groups() for m in _FILENAME.finditer(row)}
        if not names:
            continue
        dates = _MODIFIED.findall(row)
        if len(names) != 1 or len(dates) != 1:
            raise SourceError('Ambiguous OMIE catalog row')
        filename, (key, revision) = next(iter(names.items()))
        try:
            day = datetime.strptime(key, '%Y%m%d').date()
            modified = datetime.strptime(' '.join(dates[0].split()), '%d/%m/%Y %H:%M:%S')
        except ValueError as exc:
            raise SourceError('Invalid OMIE catalog date') from exc
        entry = CatalogEntry(day, int(revision), filename, modified.isoformat())
        if filename in entries and entries[filename] != entry:
            raise SourceError(f'Conflicting OMIE catalog entries for {filename}')
        entries[filename] = entry
    if not entries:
        raise SourceError('No MARGINALPDBC files found in OMIE catalog')
    result = {}
    for entry in sorted(entries.values(), key=lambda e: (e.day, e.revision)):
        result.setdefault(entry.day, []).append(entry)
    return result


class OmieSource(DataSource):
    def __init__(self, client: HttpClient):
        self.client = client
        self._catalog = None

    def entries(self, day):
        if self._catalog is None:
            try:
                response = self.client.get(CATALOG_URL, params=CATALOG_PARAMS)
            except SourceError as exc:
                raise SourceError(f'OMIE catalog: {exc}', status_code=exc.status_code) from exc
            self._catalog = parse_catalog(response.text)
        if day not in self._catalog:
            raise SourceError(f'OMIE {day}: no file in public catalog', status_code=404)
        return self._catalog[day]

    def fetch_entry(self, entry):
        try:
            response = self.client.get(DOWNLOAD_URL, params={'parents': 'marginalpdbc',
                                                            'filename': entry.filename})
        except SourceError as exc:
            raise SourceError(f'OMIE {entry.filename}: {exc}', status_code=exc.status_code) from exc
        logger.info('OMIE %s: fetched %s', entry.day, entry.filename)
        # The catalog says "Modified", not verified publication. Keep the
        # wall-clock text (ISO normalized, without assigning a timezone).
        return [replace(row, source_revision=entry.revision, source_filename=entry.filename,
                        source_catalog_modified_at=entry.modified)
                for row in parse_marginalpdbc(response.content, entry.day, datetime.now(UTC))]

    def fetch_day(self, day):
        return [row for entry in self.entries(day) for row in self.fetch_entry(entry)]

    def fetch(self, start: date, end: date):
        for day in delivery_dates(start, end):
            yield from self.fetch_day(day)


def stored_entry_complete(store, entry, snapshot_at):
    """Only a complete tagged capture with matching catalog metadata is reusable."""
    intervals = delivery_intervals(entry.day)
    captures = []
    for zone in ZONES:
        rows = store.versions(SOURCE, INDICATOR, zone, UNIT,
                              delivery_from=intervals[0][0], delivery_to=intervals[-1][1],
                              snapshot_at=snapshot_at)
        by_capture = {}
        for row in rows:
            if (row.source_revision, row.source_filename, row.source_catalog_modified_at) == (
                    entry.revision, entry.filename, entry.modified):
                by_capture.setdefault(row.retrieved_at, []).append(row)
        captures.append({capture for capture, values in by_capture.items()
                         if complete_day(values, entry.day, zone)})
    return bool(set.intersection(*captures))


def stored_day(store, day, zone, cutoff):
    intervals = delivery_intervals(day)
    return store.as_of(SOURCE, INDICATOR, zone, cutoff,
                       delivery_from=intervals[0][0], delivery_to=intervals[-1][1])
