from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

import requests
from mamba import description, it

from guess_omie_price.sources.base import Observation
from guess_omie_price.sources.http import HttpClient, SourceError
from guess_omie_price.storage.sqlite import SQLiteStore

START = datetime(2026, 12, 23, tzinfo=UTC)
PUB = START - timedelta(hours=12)


def observation(value=20, published=PUB, retrieved=None):
    return Observation("test", "price", "ES", "EUR/MWh", START,
                       START + timedelta(minutes=15), value,
                       retrieved or PUB + timedelta(hours=1), published)


with description('Data foundation'):
    with it('normalizes aware datetimes to UTC and accepts negative prices'):
        madrid = ZoneInfo('Europe/Madrid')
        obs = Observation('test', 'price', 'ES', 'EUR/MWh', START.astimezone(madrid),
                          (START + timedelta(minutes=15)).astimezone(madrid), -10, PUB, PUB)
        assert obs.delivery_start == START and obs.delivery_start.tzinfo is UTC
        assert obs.value == -10

    with it('rejects naive timestamps and nonfinite values'):
        for make in (lambda: observation(float('nan')),
                     lambda: observation(retrieved=PUB.replace(tzinfo=None))):
            try:
                make()
            except ValueError:
                pass
            else:
                raise AssertionError('Expected ValueError')

    with it('initializes storage, replays a version and preserves revisions'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'nested' / 'db.sqlite3')
            store.initialize()
            store.initialize()
            assert store.status() == []
            assert store.save([observation()]) == 1
            assert store.save([observation(retrieved=PUB + timedelta(hours=2))]) == 0
            assert store.save([observation(25, PUB + timedelta(minutes=30))]) == 1
            assert store.as_of('test', 'price', 'ES', PUB - timedelta(seconds=1)) == []
            assert store.as_of('test', 'price', 'ES', PUB)[0].value == 20
            assert store.as_of('test', 'price', 'ES', PUB + timedelta(hours=1))[0].value == 25
            assert store.status()[0]['versions'] == 2

    with it('uses retrieval time when publication is unknown'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            obs = observation(published=None)
            store.save([obs])
            assert store.as_of('test', 'price', 'ES', PUB) == []
            assert store.as_of('test', 'price', 'ES', obs.retrieved_at) == [obs]

    with it('rolls back a batch on conflicting versions'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            try:
                store.save([observation(), observation(30)])
            except ValueError:
                pass
            else:
                raise AssertionError('Expected conflicting version error')
            assert store.status() == []

    with it('configures GET retries and passes a timeout'):
        with HttpClient() as client:
            assert client.session.get_adapter('https://').max_retries.total == 2
            with patch.object(client.session, 'get') as get:
                client.get('https://example.invalid')
                get.assert_called_once_with('https://example.invalid', timeout=(5, 30))
                get.return_value.raise_for_status.assert_called_once()

    with it('raises a source error on HTTP failure'):
        with HttpClient() as client:
            with patch.object(client.session, 'get', side_effect=requests.Timeout):
                try:
                    client.get('https://example.invalid')
                except SourceError:
                    pass
                else:
                    raise AssertionError('Expected SourceError')

    with it('preserves the HTTP status without disclosing sensitive URLs'):
        with HttpClient() as client:
            response = requests.Response()
            response.status_code = 404
            response.url = 'https://example.invalid/?access_token=secret'
            with patch.object(client.session, 'get', return_value=response):
                try:
                    client.get(response.url)
                except SourceError as exc:
                    assert exc.status_code == 404
                    assert 'HTTP 404' in str(exc)
                    assert 'secret' not in str(exc) and 'example.invalid' not in str(exc)
                else:
                    raise AssertionError('Expected HTTP status error')

    with it('preserves both occurrences of a repeated local time'):
        madrid = ZoneInfo('Europe/Madrid')
        start = datetime(2026, 10, 25, 2, tzinfo=madrid)
        starts = [start, start.replace(fold=1)]
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            observations = [Observation('test', 'price', 'ES', 'EUR/MWh', t,
                                        t.astimezone(UTC) + timedelta(minutes=15), i,
                                        t.astimezone(UTC) - timedelta(days=1))
                            for i, t in enumerate(starts)]
            assert store.save(observations) == 2
            rows = store.as_of('test', 'price', 'ES', starts[1].astimezone(UTC))
            assert [r.value for r in rows] == [0, 1]
            assert rows[1].delivery_start - rows[0].delivery_start == timedelta(hours=1)

    with it('keeps distinct unknown-publication snapshots without duplicating exact replays'):
        with TemporaryDirectory() as tmp:
            store = SQLiteStore(Path(tmp) / 'db.sqlite3')
            store.initialize()
            obs = observation(published=None)
            assert store.save([obs, obs]) == 1
            assert store.save([observation(published=None, retrieved=PUB + timedelta(hours=2))]) == 1
            assert store.status()[0]['versions'] == 2
