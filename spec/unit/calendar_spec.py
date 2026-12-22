from datetime import date
from mamba import description, it
from guess_omie_price.sources.calendar import calendar_features

with description('National calendar features'):
    with it('distinguishes working days, weekends and national holidays'):
        assert calendar_features(date(2025,12,25))['is_holiday'] == 1
        assert calendar_features(date(2025,12,25), 'PT')['is_holiday'] == 1
        assert calendar_features(date(2025,12,24))['is_before_holiday'] == 1
        assert calendar_features(date(2025,12,26))['is_after_holiday'] == 1
        assert calendar_features(date(2025,12,26))['is_bridge_day'] == 1
        assert calendar_features(date(2025,12,27))['is_weekend'] == 1
        assert calendar_features(date(2025,12,27))['is_working_day'] == 0
        assert calendar_features(date(2025,12,23))['is_working_day'] == 1

    with it('computes leap days and DST according to market timezone'):
        assert calendar_features(date(2024,12,31))['day_of_year'] == 366
        assert calendar_features(date(2025,3,30))['day_duration_hours'] == 23
        assert calendar_features(date(2025,10,26))['day_duration_hours'] == 25
        assert calendar_features(date(2025,3,29))['day_duration_hours'] == 24
