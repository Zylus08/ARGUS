"""Extend an isolated synthetic browser fixture with revision and trade cases."""

from argparse import ArgumentParser
from datetime import date, datetime, timedelta
import json
from pathlib import Path

from argus.config import AppConfig
from argus.providers import FixtureProvider
from argus.storage import Store
from argus.technical_repository import TechnicalRepository
from argus.temporal import expected_intervals, fixture_calendar


def record_case(store, sessions, identifier, *, corrections):
    provider = FixtureProvider(seed=42)
    intervals = expected_intervals(sessions, '1d', identifier)[-207:]
    rows = provider.session_candles(identifier, '1d', intervals)
    with store.transaction():
        store.put_instrument({
            'id': identifier, 'symbol': identifier, 'name': 'Synthetic browser fixture',
            'sector': 'industrial', 'data_mode': 'SYNTHETIC',
        })
    repo = TechnicalRepository(store, sessions)
    for index, row in enumerate(rows if not corrections else rows[:201]):
        close = 120 if index >= 200 else 100
        row.update(open=close, high=close, low=close, close=close, volume=150 if index == 200 else 100)
        repo.process(row, as_of=datetime.fromisoformat(row['available_at']))
    if corrections:
        final = rows[200]
        observed = datetime.fromisoformat(final['available_at'])
        for revision, price in ((2, 121), (3, 100)):
            available = observed + timedelta(minutes=revision)
            repo.process(dict(final, revision=revision, open=price, high=price, low=price, close=price,
                              available_at=available.isoformat()), as_of=available)
        actions = {entry['action'] for entry in repo.history(identifier, '1d')}
        if not {'EMIT', 'REVISE', 'RETRACT'} <= actions:
            raise RuntimeError(f'Synthetic revision fixture is incomplete: {actions}')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    database = parser.parse_args().database
    if not database.is_file():
        raise SystemExit('Create a fresh synthetic demonstration database before adding browser fixtures.')
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    with Store(database) as store:
        demo = store.db.execute("SELECT 1 FROM records WHERE kind='demo_strategy' AND id='current'").fetchone()
        settings = store.db.execute("SELECT payload FROM records WHERE kind='settings' AND id='current'").fetchone()
        if not demo or not settings or not AppConfig.model_validate_json(settings[0]).market_cap:
            raise SystemExit('Browser fixtures require a seeded synthetic demonstration database.')
        instruments = store.db.execute('SELECT id, payload FROM instruments').fetchall()
        if (not any(row[0].startswith('SYN-FIN-') for row in instruments)
                or any(row[0].startswith('SYN-BROWSER-') or json.loads(row[1]).get('data_mode') != 'SYNTHETIC'
                       for row in instruments)):
            raise SystemExit('Choose a fresh synthetic demonstration database containing only seeded instruments.')
        record_case(store, sessions, 'SYN-BROWSER-REVISION', corrections=True)
        record_case(store, sessions, 'SYN-BROWSER-TRADE', corrections=False)


if __name__ == '__main__':
    main()
