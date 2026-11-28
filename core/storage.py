"""
Tempat penyimpanan data aplikasi: akun, aturan tambahan, pengaturan aturan
bawaan, dan pola kerja.

- DATABASE_URL terisi  -> PostgreSQL (mis. Neon), tabel app_documents,
  satu baris JSON per jenis data. Tabel dibuat otomatis.
- DATABASE_URL kosong  -> file JSON di folder aplikasi.

Saat pertama kali memakai database, isi file JSON yang sudah ada disalin
sekali ke database. File aslinya tidak diubah.

Galat database sengaja diteruskan sebagai exception. Mengembalikan data
kosong saat koneksi gagal berisiko menimpa data yang sudah ada.

Penguncian baca-ubah-tulis dilakukan di dalam proses oleh masing-masing
store, jadi jalankan backend sebagai satu proses saja.
"""

import json
import os
import threading
from typing import Any, Optional

TABLE = 'app_documents'

_lock = threading.RLock()
_conn = None
_table_ready = False


def database_url() -> str:
    return os.environ.get('DATABASE_URL', '').strip()


def load(key: str, path: str) -> Optional[Any]:
    """Data tersimpan, atau None bila belum ada."""
    if not database_url():
        return _read_file(path)
    select = 'SELECT data FROM %s WHERE key = %%s' % TABLE
    row = _run(select, (key,))
    if row:
        return row[0]
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as fh:      # file rusak -> galat
        data = json.load(fh)
    _run('INSERT INTO %s (key, data) VALUES (%%s, %%s::jsonb) '
         'ON CONFLICT (key) DO NOTHING RETURNING key' % TABLE,
         (key, json.dumps(data, ensure_ascii=False)))
    print('Data %s disalin dari %s ke database.' % (key, os.path.basename(path)), flush=True)
    return _run(select, (key,))[0]


def save(key: str, path: str, data: Any) -> None:
    if not database_url():
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return
    _run('INSERT INTO %s (key, data) VALUES (%%s, %%s::jsonb) '
         'ON CONFLICT (key) DO UPDATE SET data = EXCLUDED.data, updated_at = now() '
         'RETURNING key' % TABLE,
         (key, json.dumps(data, ensure_ascii=False)))


def _read_file(path: str) -> Optional[Any]:
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _run(sql: str, params: tuple):
    """Jalankan satu query dan ambil satu baris. Sambung ulang sekali bila
    koneksi terputus (Neon menidurkan database yang sedang tidak dipakai)."""
    global _conn, _table_ready
    try:
        import psycopg
    except ImportError:
        raise RuntimeError('DATABASE_URL terisi tetapi driver belum terpasang. '
                           'Jalankan: pip install -r requirements.txt')
    with _lock:
        for attempt in (1, 2):
            try:
                if _conn is None or _conn.closed:
                    # prepare_threshold=None: aman untuk connection pooler
                    _conn = psycopg.connect(database_url(), autocommit=True,
                                            connect_timeout=20, prepare_threshold=None)
                    _table_ready = False
                if not _table_ready:
                    _conn.execute(
                        'CREATE TABLE IF NOT EXISTS %s ('
                        'key text PRIMARY KEY, data jsonb NOT NULL, '
                        'updated_at timestamptz NOT NULL DEFAULT now())' % TABLE)
                    _table_ready = True
                return _conn.execute(sql, params).fetchone()
            except (psycopg.OperationalError, psycopg.InterfaceError):
                if _conn is not None:
                    _conn.close()
                _conn = None
                if attempt == 2:
                    raise
