"""Private single-owner training state and immutable original activity files."""
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

STATE_KEYS = {'journal', 'profile', 'plans', 'goals', 'schedule-view'}
HASH = re.compile(r'[a-f0-9]{64}\Z')
REQUEST_ID = re.compile(r'[a-zA-Z0-9-]{1,100}\Z')


def bounded(value, minimum, maximum):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and minimum <= value <= maximum


class StateError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def validate_values(values):
    if not isinstance(values, dict) or not values or set(values) - STATE_KEYS:
        raise StateError('Unknown state keys')
    try:
        encoded(values)
    except (ValueError, TypeError):
        raise StateError('State must contain finite JSON values')
    if 'journal' in values:
        journal = values['journal']
        if not isinstance(journal, dict) or not isinstance(journal.get('workouts'), list) or len(journal['workouts']) > 20000:
            raise StateError('Invalid journal')
        ids = set()
        for row in journal['workouts']:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or row['id'] in ids:
                raise StateError('Invalid or duplicate workout ID')
            ids.add(row['id'])
            if not isinstance(row.get('title'), str) or len(row['title']) > 1000 or row.get('sport') not in {'ride', 'run', 'swim'}:
                raise StateError('Invalid workout')
            if not isinstance(row.get('types'), list):
                raise StateError('Invalid workout types')
            if not bounded(row.get('seconds'), 0, 3599999):
                raise StateError('Invalid workout duration')
            valid_date(row.get('date'))
            if row.get('fileHash') is not None and (not isinstance(row['fileHash'], str) or not HASH.fullmatch(row['fileHash'])):
                raise StateError('Invalid original file hash')
    if 'plans' in values:
        if not isinstance(values['plans'], list) or len(values['plans']) > 50000:
            raise StateError('Invalid plans')
        ids = set()
        for plan in values['plans']:
            if not isinstance(plan, dict) or not isinstance(plan.get('id'), str) or not plan['id'] or plan['id'] in ids:
                raise StateError('Invalid or duplicate plan ID')
            valid_date(plan.get('date'))
            ids.add(plan['id'])
            if plan.get('sport') not in {'ride', 'run', 'swim'} or plan.get('zone') not in {'z2', 'tempo', 'threshold', 'vo2', 'sprints', 'technique'} or plan.get('purpose') not in {'development', 'maintenance'}:
                raise StateError('Invalid training plan category')
            if not all(bounded(plan.get(key), low, high) for key, low, high in [('reps', 1, 100), ('work', .001, 600), ('rest', 0, 60)]):
                raise StateError('Invalid training plan intervals')
            if any(not isinstance(plan.get(key), str) for key in ('target', 'notes', 'workoutId')) or (plan.get('actualWork') is not None and not bounded(plan['actualWork'], 0, 3000)):
                raise StateError('Invalid training plan details')
            if 'scheduled' in plan and not isinstance(plan['scheduled'], bool):
                raise StateError('Invalid scheduled flag')
    if 'profile' in values:
        profile = values['profile']
        if not isinstance(profile, dict) or not isinstance(profile.get('measurements'), list) or not profile['measurements']:
            raise StateError('Invalid profile')
        for item in profile['measurements']:
            if not isinstance(item, dict) or not bounded(item.get('ftp'), 1, 1000) or (item.get('weight') is not None and not bounded(item['weight'], 20, 250)) or not isinstance(item.get('method'), str):
                raise StateError('Invalid profile measurement')
            when = item.get('date')
            if not isinstance(when, str):
                raise StateError('Invalid measurement date')
            valid_date(when + '-01' if re.fullmatch(r'\d{4}-\d{2}', when) else when)
    for key in ('goals', 'schedule-view'):
        if key in values and not isinstance(values[key], dict):
            raise StateError('Invalid ' + key)


def valid_date(value):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except ValueError:
        raise StateError('Date must be YYYY-MM-DD')


class TrainingStore:
    def __init__(self, root):
        self.root = Path(root)
        self.database = self.root / 'training.sqlite3'
        self.originals = self.root / 'originals'

    def connect(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.originals.mkdir(exist_ok=True, mode=0o700)
        conn = sqlite3.connect(self.database, timeout=15)
        self.database.chmod(0o600)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript('''
          CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, payload TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL);
          INSERT OR IGNORE INTO meta VALUES(1,0);
          CREATE TABLE IF NOT EXISTS originals(hash TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, digest TEXT NOT NULL, revision INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
        ''')
        return conn

    def read(self):
        with closing(self.connect()) as conn:
            conn.execute('BEGIN')
            values = {key: json.loads(payload) for key, payload in conn.execute('SELECT key,payload FROM state')}
            revision = conn.execute('SELECT revision FROM meta WHERE id=1').fetchone()[0]
            return {'values': values, 'revision': revision}

    def snapshot(self, destination):
        destination = Path(destination)
        if destination.exists():
            raise StateError('Snapshot path already exists')
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.snapshot-', dir=destination.parent)
        os.close(fd)
        try:
            with closing(self.connect()) as source, closing(sqlite3.connect(temporary)) as target:
                source.backup(target)
            try:
                os.link(temporary, destination)
            except FileExistsError:
                raise StateError('Snapshot path already exists')
        finally:
            Path(temporary).unlink(missing_ok=True)

    def backup_before_write(self, packet):
        backup_dir = self.root / 'backups'
        backup_dir.mkdir(exist_ok=True, mode=0o700)
        today = date.today().isoformat()
        importing = 'journal' in packet['values'] and len(packet['values']) > 1
        name = today + ('-import-' + packet['request_id'] if importing else '') + '.sqlite3'
        target = backup_dir / name
        if not target.exists():
            try:
                self.snapshot(target)
            except StateError:
                if not target.exists():
                    raise
        if importing:
            with closing(sqlite3.connect(target.resolve().as_uri() + '?mode=ro', uri=True)) as restored:
                if restored.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise StateError('Import backup failed verification', 503)
                restored.execute('SELECT key,payload FROM state').fetchall()
                restored.execute('SELECT revision FROM meta WHERE id=1').fetchone()
        cutoff = (date.today() - timedelta(days=14)).isoformat()
        for path in backup_dir.glob('????-??-??*.sqlite3'):
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:-import-[a-zA-Z0-9-]{1,100})?\.sqlite3', path.name) and path.name[:10] < cutoff:
                path.unlink()

    def apply(self, packet):
        if not isinstance(packet, dict) or set(packet) != {'request_id', 'expected_revision', 'values'}:
            raise StateError('Expected request_id, expected_revision and values')
        request_id, expected = packet['request_id'], packet['expected_revision']
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
            raise StateError('Invalid request ID')
        if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
            raise StateError('Invalid revision')
        validate_values(packet['values'])
        digest = sha256(encoded(packet).encode()).hexdigest()
        # Snapshot is of the complete SQLite state; original blobs are immutable.
        with closing(self.connect()) as conn:
            pass
        self.backup_before_write(packet)
        with closing(self.connect()) as conn:
            try:
                conn.execute('BEGIN IMMEDIATE')
                previous = conn.execute('SELECT digest,revision FROM requests WHERE id=?', (request_id,)).fetchone()
                if previous:
                    if previous[0] != digest:
                        raise StateError('Request ID reused with different content', 409)
                    return {'ok': True, 'revision': previous[1]}
                revision = conn.execute('SELECT revision FROM meta WHERE id=1').fetchone()[0]
                if revision != expected:
                    raise StateError('Данные изменились в другом окне. Обнови страницу перед сохранением.', 409)
                journal = packet['values'].get('journal')
                if journal:
                    for workout in journal['workouts']:
                        key = workout.get('fileHash')
                        if key and (not conn.execute('SELECT 1 FROM originals WHERE hash=?', (key,)).fetchone() or not (self.originals / key).is_file()):
                            raise StateError('Upload the original activity file before saving its workout')
                for key, value in packet['values'].items():
                    conn.execute('INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload', (key, encoded(value)))
                revision += 1
                conn.execute('UPDATE meta SET revision=? WHERE id=1', (revision,))
                conn.execute('INSERT INTO requests(id,digest,revision) VALUES(?,?,?)', (request_id, digest, revision))
                conn.execute("DELETE FROM requests WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 days')")
                conn.commit()
                return {'ok': True, 'revision': revision}
            finally:
                if conn.in_transaction:
                    conn.rollback()

    def list_files(self):
        with closing(self.connect()) as conn:
            return [{'hash': key, 'name': name, 'size': size} for key, name, size in conn.execute('SELECT hash,name,size FROM originals ORDER BY hash')]

    def add_file(self, temporary, key, name, size):
        if not HASH.fullmatch(key) or not isinstance(name, str) or not name or len(name) > 1000:
            raise StateError('Invalid original metadata')
        destination = self.originals / key
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.stat().st_size != size or sha256(destination.read_bytes()).hexdigest() != key:
                raise StateError('Stored original checksum mismatch', 409)
        if hasattr(os, 'O_DIRECTORY'):
            fd = os.open(self.originals, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        with closing(self.connect()) as conn, conn:
            conn.execute('INSERT OR IGNORE INTO originals VALUES(?,?,?)', (key, name, size))

    def original(self, key):
        if not isinstance(key, str) or not HASH.fullmatch(key):
            raise StateError('Invalid original hash', 404)
        with closing(self.connect()) as conn:
            row = conn.execute('SELECT name,size FROM originals WHERE hash=?', (key,)).fetchone()
        if row is None or not (self.originals / key).is_file():
            raise StateError('Original not found', 404)
        return self.originals / key, row[0]
