"""
Pola kerja (preset) yang dibuat dan dikelola admin.

Sebuah pola kerja menentukan daftar shift beserta jam-nya dan nilai aturan
utama (durasi shift, hari kerja berturut, jam per minggu, jeda antar shift,
kebutuhan personel). Pola disimpan di patterns.json sehingga berlaku untuk
semua pengguna. Admin dapat membuat pola baru secara manual atau dengan
menuliskannya dalam kalimat biasa (lihat core/rule_translator.py).

Mesin optimasi tetap memakai tiga profil internal ('high', 'medium', 'low')
untuk memilih kolom batas pada CONSTRAINT_SCHEMA. Pola baru memakai profil
'high'; nilai yang ditulis admin menimpa kolom profil tersebut.
"""

import json
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from .config import CONSTRAINT_SCHEMA, default_constraint_values

BASES = ('high', 'medium', 'low')
MAX_SHIFTS = 8

# Parameter utama yang ditampilkan di editor pola, dipetakan ke kolom
# CONSTRAINT_SCHEMA sesuai profil internal pola.
PARAMS: List[Dict[str, Any]] = [
    dict(key='shift_hours', label='Durasi shift maksimal', unit='jam',
         fields={'high': 'max_shift_high', 'medium': 'max_shift_medium', 'low': 'max_shift_low'}),
    dict(key='night_shift_hours', label='Durasi shift malam maksimal', unit='jam',
         fields='max_shift_night'),
    dict(key='consecutive_days', label='Hari kerja berturut maksimal', unit='hari',
         fields={'high': 'max_consecutive_high', 'medium': 'max_consecutive_low_medium',
                 'low': 'max_consecutive_low_medium'}),
    dict(key='weekly_hours', label='Jam kerja per minggu maksimal', unit='jam',
         fields={'high': 'max_weekly_hours_high', 'medium': 'max_weekly_hours_low_medium',
                 'low': 'max_weekly_hours_low_medium'}),
    dict(key='rest_between_hours', label='Jeda antar shift minimal', unit='jam',
         fields='min_rest_between_shifts'),
    dict(key='max_consecutive_nights', label='Shift malam berturut maksimal', unit='kali',
         fields='max_consecutive_night'),
    dict(key='min_per_shift', label='Personel minimal per shift', unit='orang',
         fields='min_controllers_per_shift'),
    dict(key='target_per_shift', label='Target personel per shift', unit='orang',
         fields='target_controllers_per_shift'),
]

_SPEC = {c['field']: c for c in CONSTRAINT_SCHEMA}


class PatternError(ValueError):
    """Data pola kerja tidak valid."""


def param_field(key: str, base: str) -> Optional[str]:
    for p in PARAMS:
        if p['key'] == key:
            f = p['fields']
            return f.get(base) if isinstance(f, dict) else f
    return None


def _clamp(field: str, value: Any) -> Any:
    spec = _SPEC[field]
    v = float(value)
    v = max(float(spec['min']), min(float(spec['max']), v))
    return v if isinstance(spec['default'], float) else int(round(v))


def _is_night(start: float, end: float, ws: float, we: float) -> bool:
    segs = [(start, end)] if end > start else [(start, 24.0), (0.0, end)]
    return any(a < we and b > ws for a, b in segs)


def _duration(start: float, end: float) -> float:
    return (end - start) if end > start else (24.0 - start + end)


def normalize_pattern(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Validasi dan rapikan data pola dari admin atau dari penerjemah."""
    if not isinstance(raw, dict):
        raise PatternError('Data pola tidak valid.')
    name = ' '.join(str(raw.get('name') or '').split())[:60]
    if not name:
        raise PatternError('Nama pola wajib diisi.')
    base = raw.get('base') if raw.get('base') in BASES else 'high'

    # Nilai aturan: boleh berupa kolom asli (values) atau parameter utama (params)
    values: Dict[str, Any] = {}
    for k, v in (raw.get('values') or {}).items():
        if k in _SPEC and v is not None and v != '':
            try:
                values[k] = _clamp(k, v)
            except (TypeError, ValueError):
                continue
    for k, v in (raw.get('params') or {}).items():
        f = param_field(k, base)
        if f and v is not None and v != '':
            try:
                values[f] = _clamp(f, v)
            except (TypeError, ValueError):
                continue

    merged = default_constraint_values()
    merged.update(values)
    ws, we = float(merged['night_window_start']), float(merged['night_window_end'])

    shifts = []
    for i, s in enumerate((raw.get('shifts') or [])[:MAX_SHIFTS]):
        if not isinstance(s, dict):
            continue
        try:
            start = float(s.get('start')) % 24.0
            end = float(s.get('end')) % 24.0 or 24.0
        except (TypeError, ValueError):
            raise PatternError('Jam shift ke-%d tidak valid.' % (i + 1))
        if start == end % 24.0:
            raise PatternError('Shift ke-%d punya jam mulai dan selesai yang sama.' % (i + 1))
        sid = 'S%d' % (len(shifts) + 1)
        shifts.append(dict(
            id=sid,
            name=' '.join(str(s.get('name') or 'Shift %d' % (len(shifts) + 1)).split())[:30],
            start=round(start * 4) / 4, end=round(end * 4) / 4,
            is_night=_is_night(start, end, ws, we),
        ))
    if not shifts:
        raise PatternError('Pola harus punya minimal satu shift.')

    # Durasi shift maksimal mengikuti shift terpanjang bila admin tidak mengisinya,
    # agar pola tidak langsung melanggar aturannya sendiri.
    day_f = param_field('shift_hours', base)
    day_len = [_duration(s['start'], s['end']) for s in shifts if not s['is_night']]
    night_len = [_duration(s['start'], s['end']) for s in shifts if s['is_night']]
    if day_f not in values and day_len:
        values[day_f] = _clamp(day_f, max(day_len))
    if 'max_shift_night' not in values and night_len:
        values['max_shift_night'] = _clamp('max_shift_night', max(night_len))

    return {
        'name': name,
        'description': ' '.join(str(raw.get('description') or '').split())[:240],
        'base': base,
        'shifts': shifts,
        'values': values,
        'source_text': str(raw.get('source_text') or '')[:2000],
    }


def pattern_params(p: Dict[str, Any]) -> Dict[str, Any]:
    """Nilai parameter utama sebuah pola (untuk ditampilkan di editor)."""
    merged = default_constraint_values()
    merged.update(p.get('values') or {})
    return {x['key']: merged[param_field(x['key'], p['base'])] for x in PARAMS}


# Pola awal saat patterns.json belum ada. Bersifat umum dan dapat
# diubah atau dihapus admin.
DEFAULT_PATTERNS: List[Dict[str, Any]] = [
    dict(id='tiga-shift', name='3 shift 24 jam',
         description='Pagi, siang, dan malam masing-masing 8 jam. Cocok untuk layanan yang buka sepanjang hari.',
         base='high',
         shifts=[dict(name='Pagi', start=7, end=15), dict(name='Siang', start=15, end=23),
                 dict(name='Malam', start=23, end=7)],
         params=dict(min_per_shift=3, target_per_shift=4)),
    dict(id='dua-shift', name='2 shift',
         description='Dua shift 9 jam, tanpa shift malam.',
         base='medium',
         shifts=[dict(name='Pagi', start=6, end=15), dict(name='Siang', start=15, end=24)],
         params=dict(weekly_hours=48, min_per_shift=3, target_per_shift=4)),
    dict(id='satu-shift', name='1 shift harian',
         description='Satu shift kantor setiap hari, 08.00 sampai 17.00.',
         base='low',
         shifts=[dict(name='Harian', start=8, end=17)],
         params=dict(weekly_hours=48, min_per_shift=3, target_per_shift=4)),
]


class PatternStore:
    """Penyimpanan pola kerja di file JSON (ditulis atomik)."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def _defaults(self) -> List[Dict[str, Any]]:
        out = []
        for d in DEFAULT_PATTERNS:
            p = normalize_pattern(d)
            p.update(id=d['id'], created_at='', updated_at='')
            out.append(p)
        return out

    def _read(self) -> List[Dict[str, Any]]:
        try:
            with open(self.path, encoding='utf-8') as fh:
                data = json.load(fh)
            items = data.get('patterns') if isinstance(data, dict) else None
        except (OSError, ValueError):
            items = None
        if not items:
            return self._defaults()
        return items

    def _write(self, items: List[Dict[str, Any]]) -> None:
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump({'patterns': items}, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._read()

    def get(self, pid: str) -> Optional[Dict[str, Any]]:
        items = self.list()
        for p in items:
            if p['id'] == pid:
                return p
        return None

    def resolve(self, pid: str) -> Dict[str, Any]:
        """Pola dengan id tsb, atau pola pertama bila tidak ditemukan."""
        items = self.list()
        return next((p for p in items if p['id'] == pid), items[0])

    def create(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        p = normalize_pattern(raw)
        now = time.strftime('%Y-%m-%dT%H:%M:%S')
        p.update(id=uuid.uuid4().hex[:10], created_at=now, updated_at=now)
        with self._lock:
            items = self._read()
            if len(items) >= 50:
                raise PatternError('Maksimal 50 pola kerja.')
            items.append(p)
            self._write(items)
        return p

    def update(self, pid: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            items = self._read()
            for i, old in enumerate(items):
                if old['id'] == pid:
                    p = normalize_pattern(dict(raw, base=raw.get('base') or old.get('base')))
                    p.update(id=pid, created_at=old.get('created_at', ''),
                             updated_at=time.strftime('%Y-%m-%dT%H:%M:%S'))
                    items[i] = p
                    self._write(items)
                    return p
        raise PatternError('Pola tidak ditemukan.')

    def delete(self, pid: str) -> None:
        with self._lock:
            items = self._read()
            rest = [p for p in items if p['id'] != pid]
            if len(rest) == len(items):
                raise PatternError('Pola tidak ditemukan.')
            if not rest:
                raise PatternError('Minimal harus ada satu pola kerja.')
            self._write(rest)
