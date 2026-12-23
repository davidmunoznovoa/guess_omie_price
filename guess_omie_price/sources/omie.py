"""OMIE public day-ahead prices (MARGINALPDBC)."""
import logging
import re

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


class OmieSource(DataSource):
    def __init__(self, client: HttpClient):
        self.client = client

    def _download(self, filename):
        try:
            return self.client.get(DOWNLOAD_URL, params={'parents': 'marginalpdbc', 'filename': filename})
        except SourceError as exc:
            raise SourceError(f'OMIE {filename}: {exc}', status_code=exc.status_code) from exc

    def _revised_filename(self, day):
        # The public archive can retain only the revised file (e.g. .2).
        # Discover the exact delivery date rather than guessing suffixes.
        try:
            response = self.client.get(CATALOG_URL, params=CATALOG_PARAMS)
        except SourceError as exc:
            raise SourceError(f'OMIE {day}: revision listing failed: {exc}',
                              status_code=exc.status_code) from exc

        stem = f'marginalpdbc_{day:%Y%m%d}'
        pattern = rf'(?<![\w.-]){re.escape(stem)}\.([1-9]\d*)(?![\w.-])'
        revisions = [int(n) for n in re.findall(pattern, response.text) if int(n) > 1]
        if not revisions:
            raise SourceError(f'OMIE {stem}.1: HTTP 404; no revision found in public listing',
                              status_code=404)
        return f'{stem}.{max(revisions)}'

    def fetch_day(self, day):
        filename = f'marginalpdbc_{day:%Y%m%d}.1'
        try:
            response = self._download(filename)
        except SourceError as exc:
            if exc.status_code != 404:
                raise
            filename = self._revised_filename(day)
            logger.info('OMIE %s: fetching listed revision %s', day, filename)
            response = self._download(filename)
        # No proven publication timestamp: do not infer one from delivery date or HTTP headers.
        return parse_marginalpdbc(response.content, day, datetime.now(UTC))

    def fetch(self, start: date, end: date):
        for day in delivery_dates(start, end):
            yield from self.fetch_day(day)


def stored_day(store, day, zone, cutoff):
    intervals = delivery_intervals(day)
    return store.as_of(SOURCE, INDICATOR, zone, cutoff,
                       delivery_from=intervals[0][0], delivery_to=intervals[-1][1])
