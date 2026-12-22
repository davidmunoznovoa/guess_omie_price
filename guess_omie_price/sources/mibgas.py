"""MIBGAS annual workbooks, delivery-labelled indices and daily products."""
import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from math import isfinite
from pathlib import Path
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from guess_omie_price.sources.base import DataSource, Observation, as_utc
from guess_omie_price.sources.http import SourceError

TZ = ZoneInfo('Europe/Madrid')
SOURCE = 'MIBGAS'
ZONE = 'ES'
UNIT = 'EUR/MWh'
URL = 'https://www.mibgas.es/es/file-access/'
INDEX_SHEET = 'MIBGAS Indexes'
TRADING_SHEET = 'Trading Data PVB&VTP'
IMBALANCE_SHEET = 'Prices PVB&VTP Imbalances Rates'
INDEX_COLUMNS = {
    'MIBGAS PVB Average Price Index Day-Ahead [EUR/MWh]': 'pvb_api_day_ahead',
    'MIBGAS PVB Last Price Index Day-Ahead [EUR/MWh]': 'pvb_lpi_day_ahead',
    'MIBGAS-ES Index [EUR/MWh]': 'mibgas_es_index',
}
IMBALANCE_COLUMNS = {
    'Weighted average price [EUR/MWh]': 'pvb_weighted_average_price',
    'Marginal purchase price [EUR/MWh]': 'pvb_marginal_purchase_price',
    'Marginal sales Price [EUR/MWh]': 'pvb_marginal_sales_price',
}
TRADE_COLUMNS = {
    'Auction Price [EUR/MWh]': 'auction_price',
    'Reference Price [EUR/MWh]': 'reference_price',
    'Last Price [EUR/MWh]': 'last_price',
}
PRODUCTS = {f'GDAES_D+{n}': n for n in (1, 2, 3)}


def gas_interval(day):
    return (datetime.combine(day, time(6), TZ).astimezone(UTC),
            datetime.combine(day + timedelta(days=1), time(6), TZ).astimezone(UTC))


def header(value):
    return ' '.join(value.split()).casefold() if isinstance(value, str) else ''


def records(workbook, sheet, required):
    rows = workbook[sheet].values
    columns = {}
    for i, value in enumerate(next(rows)):
        name = header(value)
        if name:
            if name in columns:
                raise ValueError(f'Duplicate column in {sheet}: {name}')
            columns[name] = i
    missing = [key for key in required if header(key) not in columns]
    if missing:
        raise ValueError(f'Missing columns in {sheet}: {missing}')
    for row in rows:
        if all(value is None for value in row):
            continue
        yield {key: row[columns[header(key)]] for key in required}


def day_value(value):
    if isinstance(value, datetime) and value.time() == time.min:
        return value.date()
    if type(value) is date:
        return value
    raise ValueError(f'Invalid gas date: {value!r}')


def price_value(value):
    if value is None or (isinstance(value, str) and value.strip() in ('', '-', 'N/A')):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f'Invalid gas price: {value!r}')
    return float(value)


def parse_workbook(content, start, end, retrieved_at, *, trading_only=False):
    """Return prices in the requested delivery date range; no inferred publication.

    Daily product lead is encoded in the indicator. For these products the
    trading day is uniquely recoverable as delivery date minus that lead.
    Multi-day products are deliberately excluded until session identity is modelled.
    """
    if start > end:
        raise ValueError('Start date must not follow end date')
    retrieved_at = as_utc(retrieved_at)
    results = {}

    def add(day, indicator, raw):
        value = price_value(raw)
        if value is None:
            return
        a, b = gas_interval(day)
        obs = Observation(SOURCE, indicator, ZONE, UNIT, a, b, value, retrieved_at)
        key = (day, indicator)
        if key in results and results[key] != obs:
            raise ValueError(f'Conflicting gas record: {key}')
        results[key] = obs

    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        try:
            if not trading_only:
                for row in records(workbook, INDEX_SHEET, ('Delivery day', *INDEX_COLUMNS)):
                    day = day_value(row['Delivery day'])
                    if start <= day <= end:
                        for column, indicator in INDEX_COLUMNS.items():
                            add(day, indicator, row[column])
                for row in records(workbook, IMBALANCE_SHEET, ('Date', 'Zone', *IMBALANCE_COLUMNS)):
                    if row['Zone'] != ZONE:
                        continue
                    day = day_value(row['Date'])
                    if start <= day <= end:
                        for column, indicator in IMBALANCE_COLUMNS.items():
                            add(day, indicator, row[column])
            required = ('Trading day', 'Product', 'Place of delivery', 'Area',
                        'First Day Delivery', 'Last Day Delivery', *TRADE_COLUMNS)
            for row in records(workbook, TRADING_SHEET, required):
                lead = PRODUCTS.get(row['Product'])
                if lead is None or row['Area'] != ZONE or row['Place of delivery'] != 'PVB':
                    continue
                day = day_value(row['First Day Delivery'])
                if not start <= day <= end:
                    continue
                trading = day_value(row['Trading day'])
                if day_value(row['Last Day Delivery']) != day or day - trading != timedelta(days=lead):
                    raise ValueError(f'Unexpected daily product delivery: {row["Product"]}, {trading}, {day}')
                for column, suffix in TRADE_COLUMNS.items():
                    add(day, f'pvb_d{lead}_{suffix}', row[column])
        finally:
            workbook.close()
    except (KeyError, ValueError, TypeError, BadZipFile, InvalidFileException, StopIteration, OSError) as exc:
        raise SourceError(f'Invalid MIBGAS workbook: {exc}') from exc
    return sorted(results.values(), key=lambda o: (o.delivery_start, o.indicator))


def capture_metadata(path, content):
    """Record first local inspection of these exact bytes, not filesystem mtime."""
    digest = hashlib.sha256(content).hexdigest()
    meta = path.with_suffix('.capture.json')
    if meta.exists():
        try:
            data = json.loads(meta.read_text(encoding='utf-8'))
            if data['sha256'] == digest:
                stamp = as_utc(datetime.fromisoformat(data['retrieved_at']))
                if stamp <= datetime.now(UTC):
                    return stamp
        except (ValueError, KeyError, TypeError):
            pass
    stamp = datetime.now(UTC)
    temporary = meta.with_suffix('.tmp')
    temporary.write_text(json.dumps({'sha256': digest, 'retrieved_at': stamp.isoformat()}), encoding='utf-8')
    temporary.replace(meta)
    return stamp


class MibgasSource(DataSource):
    def __init__(self, client, cache_dir='data/mibgas', *, refresh=False, local_only=False):
        if refresh and local_only:
            raise ValueError('--refresh and --local-only are incompatible for MIBGAS')
        self.client = client
        self.cache_dir = Path(cache_dir)
        self.refresh = refresh
        self.local_only = local_only
        self.downloaded_years = 0
        self.cached_years = 0

    def fetch(self, start, end):
        if start > end or start.year < 2023:
            raise ValueError('MIBGAS delivery range must start in 2023 or later and be ordered')
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        current_year = datetime.now(TZ).year
        # A session at the end of December can refer to delivery next January.
        first_year = (start - timedelta(days=3)).year
        for year in range(first_year, end.year + 1):
            filename = f'MIBGAS_Data_{year}.xlsx'
            path = self.cache_dir / filename
            download = not self.local_only and (self.refresh or not path.is_file() or year >= current_year)
            if download:
                content = self.client.get(URL + filename, params={'path': f'AGNO_{year}/XLS'}).content
                # Validate before replacing a usable cached file.
                parse_workbook(content, start, end, datetime.now(UTC), trading_only=year < start.year)
                temporary = path.with_suffix('.tmp')
                temporary.write_bytes(content)
                temporary.replace(path)
                self.downloaded_years += 1
            else:
                if not path.is_file():
                    raise SourceError(f'Missing local workbook: {path}')
                content = path.read_bytes()
                self.cached_years += 1
            stamp = capture_metadata(path, content)
            yield from parse_workbook(content, start, end, stamp, trading_only=year < start.year)
