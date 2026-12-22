"""National calendar features, generated locally rather than persisted."""
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Madrid')


def calendar_features(day, country='ES'):
    import holidays

    if country not in ('ES', 'PT'):
        raise ValueError('Unsupported calendar country')
    days = holidays.country_holidays(country, years=[day.year - 1, day.year, day.year + 1])
    previous, following = day - timedelta(days=1), day + timedelta(days=1)
    def off(d):
        return d.weekday() >= 5 or d in days
    start = datetime.combine(day, time.min, TZ).astimezone(UTC)
    end = datetime.combine(following, time.min, TZ).astimezone(UTC)
    return {
        'day_of_week': day.weekday(), 'day_of_year': day.timetuple().tm_yday,
        'month': day.month, 'is_weekend': int(day.weekday() >= 5),
        'is_holiday': int(day in days), 'is_working_day': int(not off(day)),
        'is_before_holiday': int(following in days), 'is_after_holiday': int(previous in days),
        'is_bridge_day': int(not off(day) and off(previous) and off(following)),
        'day_duration_hours': int((end - start).total_seconds() // 3600),
    }
