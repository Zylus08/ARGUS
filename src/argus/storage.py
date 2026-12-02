"""Small SQLite store. Incoming revisions are immutable and idempotent."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ':memory:':
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA busy_timeout=5000')
        self.db.execute('PRAGMA journal_mode=WAL')
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            self.db.close()
            raise RuntimeError(f'Unsupported database schema version {version}')
        if version == 0:
            self.db.executescript('''
            BEGIN;
            CREATE TABLE instruments (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE snapshots (id TEXT PRIMARY KEY, observed_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE memberships (snapshot_id TEXT NOT NULL REFERENCES snapshots(id), instrument_id TEXT NOT NULL REFERENCES instruments(id), PRIMARY KEY(snapshot_id,instrument_id));
            CREATE TABLE mappings (id TEXT PRIMARY KEY, instrument_id TEXT NOT NULL REFERENCES instruments(id), payload TEXT NOT NULL);
            CREATE TABLE candles (instrument_id TEXT NOT NULL REFERENCES instruments(id), timeframe TEXT NOT NULL, start TEXT NOT NULL, source TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>=0), available_at TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(instrument_id,timeframe,start,source,revision));
            CREATE TABLE records (kind TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,id));
            CREATE INDEX candles_lookup ON candles(instrument_id,timeframe,start);
            PRAGMA user_version=1;
            COMMIT;
            ''')

    @contextmanager
    def transaction(self):
        try:
            with self.db:
                yield self
        except sqlite3.Error:
            raise

    @staticmethod
    def _json(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)

    def _immutable(self, sql, params, check_sql, keys, payload):
        existing = self.db.execute(check_sql, keys).fetchone()
        encoded = self._json(payload)
        if existing:
            if existing[0] != encoded:
                raise ValueError('immutable identity already exists with different content')
            return False
        self.db.execute(sql, (*params, encoded))
        return True

    def put_instrument(self, instrument):
        return self._immutable('INSERT INTO instruments VALUES (?,?)', (instrument['id'],),
                               'SELECT payload FROM instruments WHERE id=?', (instrument['id'],), instrument)

    def put_snapshot(self, snapshot, instrument_ids):
        instrument_ids = list(instrument_ids)
        existing = self.db.execute('SELECT 1 FROM snapshots WHERE id=?', (snapshot['id'],)).fetchone()
        if existing:
            members = {r[0] for r in self.db.execute('SELECT instrument_id FROM memberships WHERE snapshot_id=?', (snapshot['id'],))}
            if members != set(instrument_ids):
                raise ValueError('snapshot membership cannot be changed; create a new snapshot')
        self._immutable('INSERT INTO snapshots VALUES (?,?,?)', (snapshot['id'], snapshot['observed_at']),
                        'SELECT payload FROM snapshots WHERE id=?', (snapshot['id'],), snapshot)
        for instrument_id in instrument_ids:
            self.db.execute('INSERT OR IGNORE INTO memberships VALUES (?,?)', (snapshot['id'], instrument_id))

    def put_mapping(self, mapping):
        return self._immutable('INSERT INTO mappings VALUES (?,?,?)', (mapping['id'], mapping['instrument_id']),
                               'SELECT payload FROM mappings WHERE id=?', (mapping['id'],), mapping)

    def put_candle(self, candle):
        from argus.historical import validate_candle
        validate_candle(candle)
        key = (candle['instrument_id'], candle['timeframe'], candle['start'], candle['source'], candle['revision'])
        return self._immutable('INSERT INTO candles VALUES (?,?,?,?,?,?,?)', (*key, candle['available_at']),
                               'SELECT payload FROM candles WHERE instrument_id=? AND timeframe=? AND start=? AND source=? AND revision=?', key, candle)

    def put_record(self, kind, identity, payload):
        return self._immutable('INSERT INTO records VALUES (?,?,?)', (kind, identity),
                               'SELECT payload FROM records WHERE kind=? AND id=?', (kind, identity), payload)

    def count(self, table):
        if table not in {'instruments', 'snapshots', 'memberships', 'mappings', 'candles', 'records'}:
            raise ValueError('invalid table')
        return self.db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
