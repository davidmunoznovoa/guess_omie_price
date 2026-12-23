"""Deterministic calendar features, independent of market observations."""
from calendar import isleap
from dataclasses import dataclass
from hashlib import sha256
from importlib import resources
from importlib.metadata import PackageNotFoundError, version
from math import cos, sin, tau
from pathlib import Path
from zoneinfo import TZPATH

from guess_omie_price.sources.calendar import calendar_features

SOURCE = 'CALENDAR'
TIMEZONE = 'Europe/Madrid'
COUNTRIES = ('ES', 'PT')
SHARED = {'day_of_week': '1', 'day_of_year': '1', 'month': '1',
          'is_weekend': '1', 'day_duration_hours': 'h'}
NATIONAL = ('is_holiday', 'is_working_day', 'is_before_holiday',
            'is_after_holiday', 'is_bridge_day')
CYCLIC = ('week_sin', 'week_cos', 'year_sin', 'year_cos')


@dataclass(frozen=True, slots=True)
class Metric:
    name: str
    indicator: str
    zone: str
    unit: str
    operation: str = 'calendar'


METRICS = (
    *(Metric(f'calendar_{key}', key, 'ES-PT', unit) for key, unit in SHARED.items()),
    *(Metric(f'calendar_{country.lower()}_{key}', key, country, '1')
      for country in COUNTRIES for key in NATIONAL),
    *(Metric(f'calendar_{key}', key, 'ES-PT', '1', 'cyclic') for key in CYCLIC),
)


def calculate(day):
    """Use delivery date D, not the date of the prediction or its cutoff."""
    national = {country: calendar_features(day, country) for country in COUNTRIES}
    result = {f'calendar_{key}': national['ES'][key] for key in SHARED}
    for country in COUNTRIES:
        result.update({f'calendar_{country.lower()}_{key}': national[country][key]
                       for key in NATIONAL})
    week = tau * day.weekday() / 7
    year = tau * (day.timetuple().tm_yday - 1) / (366 if isleap(day.year) else 365)
    result.update(calendar_week_sin=sin(week), calendar_week_cos=cos(week),
                  calendar_year_sin=sin(year), calendar_year_cos=cos(year))
    return result


def _version(distribution):
    try:
        return version(distribution)
    except PackageNotFoundError:
        return None


def _timezone_fingerprint():
    # Match the usual ZoneInfo search order: system TZPATH, then tzdata.
    for directory in TZPATH:
        path = Path(directory) / TIMEZONE
        if path.is_file():
            return {'provider': 'system', 'sha256': sha256(path.read_bytes()).hexdigest()}
    try:
        data = resources.files('tzdata.zoneinfo.Europe').joinpath('Madrid').read_bytes()
    except (ModuleNotFoundError, FileNotFoundError):
        return {'provider': 'unknown', 'sha256': None}
    return {'provider': 'tzdata', 'sha256': sha256(data).hexdigest()}


def metadata():
    """Describe the installed rules, not historical publication evidence."""
    return {'source': SOURCE, 'countries': list(COUNTRIES), 'scope': 'national',
            'holidays_version': _version('holidays'), 'tzdata_version': _version('tzdata'),
            'timezone': TIMEZONE, 'timezone_rules': _timezone_fingerprint(),
            'availability': 'deterministic_current_rules',
            'historical_holiday_availability_verified': False}
