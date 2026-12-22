"""Hourly D+1 peninsular energy forecasts from the ESIOS API."""
import time as clock
from datetime import UTC, date, datetime, time, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

from guess_omie_price.sources.base import DataSource, Observation, as_utc
from guess_omie_price.sources.http import HttpClient, SourceError

SOURCE = 'ESIOS'
ZONE = 'ES-PEN'
UNIT = 'MWh'
GEO_ID = 8741
INDICATORS = {
    1775: 'demand_forecast_d1',
    1777: 'wind_forecast_d1',
    1779: 'pv_forecast_d1',
    10358: 'wind_pv_forecast_d1',
}
URL = 'https://api.esios.ree.es/indicators'
TZ = ZoneInfo('Europe/Madrid')
HOUR = timedelta(hours=1)


def hourly_intervals(day):
    start = datetime.combine(day, time.min, TZ).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, TZ).astimezone(UTC)
    return [(start + i * HOUR, start + (i + 1) * HOUR)
            for i in range((end - start) // HOUR)]


def parse_forecast(payload, indicator_id, day, retrieved_at):
    """Validate one day without treating response-level update as publication."""
    try:
        data = payload['indicator']
        if data['id'] != indicator_id:
            raise ValueError('Unexpected indicator')
        if {m['id'] for m in data['magnitud']} != {13} or {t['id'] for t in data['tiempo']} != {4}:
            raise ValueError('Unexpected magnitude or resolution')
        if GEO_ID not in {g['geo_id'] for g in data['geos']}:
            raise ValueError('Missing peninsular geography')
        updated = data.get('values_updated_at')
        updated = as_utc(datetime.fromisoformat(updated)) if updated is not None else None
        if updated is not None and updated > as_utc(retrieved_at):
            raise ValueError('Update follows retrieval')
        expected = dict(hourly_intervals(day))
        observations = {}
        for row in data['values']:
            if row['geo_id'] != GEO_ID:
                continue
            start = as_utc(datetime.fromisoformat(row['datetime_utc']))
            if start != as_utc(datetime.fromisoformat(row['datetime'])):
                raise ValueError('Inconsistent timestamps')
            if start not in expected or start in observations:
                raise ValueError('Unexpected or duplicate interval')
            value = row['value']
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise ValueError('Invalid energy value')
            observations[start] = Observation(SOURCE, INDICATORS[indicator_id], ZONE, UNIT,
                                              start, expected[start], float(value), retrieved_at,
                                              source_updated_at=updated)
        if observations.keys() != expected.keys():
            raise ValueError('Incomplete hourly forecast')
        return [observations[t] for t in sorted(observations)]
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise SourceError(f'ESIOS {indicator_id} {day}: invalid or incomplete forecast ({exc})') from exc


class EsiosSource(DataSource):
    def __init__(self, client: HttpClient, token: str):
        if not token or not token.strip():
            raise SourceError('ESIOS_TOKEN is required')
        self.client = client
        self.headers = {'Accept': 'application/json; application/vnd.esios-api-v1+json',
                        'x-api-key': token.strip()}
        self._requested = False

    def fetch_indicator(self, indicator_id, day):
        if self._requested:
            clock.sleep(1)
        self._requested = True
        start = datetime.combine(day, time.min, TZ)
        end = datetime.combine(day + timedelta(days=1), time.min, TZ) - timedelta(seconds=1)
        try:
            response = self.client.get(f'{URL}/{indicator_id}', headers=self.headers,
                                       params={'start_date': start.isoformat(), 'end_date': end.isoformat()},
                                       allow_redirects=False)
            if not 200 <= response.status_code < 300:
                raise SourceError('Unexpected HTTP status')
            payload = response.json()
        except (SourceError, ValueError) as exc:
            raise SourceError(f'ESIOS {indicator_id} {day}: acquisition failed') from exc
        return parse_forecast(payload, indicator_id, day, datetime.now(UTC))

    def fetch_day(self, day):
        return [row for indicator_id in INDICATORS for row in self.fetch_indicator(indicator_id, day)]

    def fetch(self, start: date, end: date):
        if start > end:
            raise ValueError('Start date must not follow end date')
        for i in range((end - start).days + 1):
            yield from self.fetch_day(start + timedelta(days=i))


def stored_day(store, day, indicator, cutoff):
    intervals = hourly_intervals(day)
    return store.as_of(SOURCE, indicator, ZONE, cutoff,
                       delivery_from=intervals[0][0], delivery_to=intervals[-1][1])


def complete_day(rows, day, indicator):
    rows = list(rows)
    expected = set(hourly_intervals(day))
    return (len(rows) == len(expected)
            and all((r.source, r.indicator, r.zone, r.unit) == (SOURCE, indicator, ZONE, UNIT) for r in rows)
            and {(r.delivery_start, r.delivery_end) for r in rows} == expected)
