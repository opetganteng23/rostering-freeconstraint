"""
Arsip roster per bulan.

Setiap roster yang selesai disusun disimpan ke bulan periodenya (YYYY-MM),
supaya roster bulan lalu bisa dibuka lagi dari halaman Hasil roster.
Satu bulan menyimpan beberapa versi terakhir (MAX_VERSIONS); versi terbaru
yang tampil lebih dulu.

Penyimpanan lewat core/storage.py: PostgreSQL bila DATABASE_URL terisi,
selain itu file JSON di folder ROSTER_DIR (default: folder rosters/).
  - roster_index        -> ringkasan semua bulan (untuk daftar & pemilih)
  - roster:YYYY-MM      -> isi lengkap versi-versi roster bulan itu
"""

import os
import re
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from core import storage

MAX_VERSIONS = 5
_MONTH = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')


def valid_month(month: str) -> bool:
    return bool(_MONTH.match(str(month or '')))


def _summary(entry: Dict[str, Any]) -> Dict[str, Any]:
    st = (entry.get('result') or {}).get('stats') or {}
    return {
        'id': entry['id'],
        'saved_at': entry.get('saved_at'),
        'saved_by': entry.get('saved_by', ''),
        'pattern_name': st.get('pattern_name', ''),
        'algorithm': (entry.get('result') or {}).get('algorithm_name', ''),
        'personnel_count': st.get('personnel_count', 0),
        'days': st.get('days', 0),
        'fitness_pct': st.get('fitness_pct', 0),
        'hard_violations': st.get('hard_violations', 0),
        'soft_violations': st.get('soft_violations', 0),
    }


class RosterArchive:
    def __init__(self, folder: str):
        self.folder = folder
        self._lock = threading.RLock()

    # -- path file JSON (dipakai bila tidak ada database) --------------
    def _path(self, name: str) -> str:
        if not storage.database_url():
            os.makedirs(self.folder, exist_ok=True)
        return os.path.join(self.folder, name + '.json')

    def _index(self) -> Dict[str, Any]:
        return storage.load('roster_index', self._path('index')) or {'months': {}}

    def months(self) -> List[Dict[str, Any]]:
        """Daftar bulan yang punya roster, terbaru dulu."""
        idx = self._index().get('months', {})
        out = []
        for m, versions in idx.items():
            if versions:
                out.append({'month': m, 'versions': versions})
        return sorted(out, key=lambda x: x['month'], reverse=True)

    def get(self, month: str, version: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if not valid_month(month):
            return None
        doc = storage.load('roster:' + month, self._path(month)) or {}
        items = doc.get('versions', [])
        if not items:
            return None
        if version:
            items = [v for v in items if v.get('id') == version]
            if not items:
                return None
        return items[0]

    def save(self, month: str, result: Dict[str, Any], saved_by: str = '',
             personnel: Optional[List[Dict[str, Any]]] = None,
             pattern_id: str = '') -> Dict[str, Any]:
        if not valid_month(month):
            raise ValueError('Bulan tidak valid: %r' % month)
        entry = {
            'id': uuid.uuid4().hex[:10],
            'saved_at': datetime.now().isoformat(timespec='seconds'),
            'saved_by': saved_by,
            'pattern_id': pattern_id,
            'personnel': personnel or [],
            'result': result,
        }
        with self._lock:
            path = self._path(month)
            doc = storage.load('roster:' + month, path) or {}
            items = [entry] + list(doc.get('versions', []))
            items = items[:MAX_VERSIONS]
            storage.save('roster:' + month, path, {'month': month, 'versions': items})
            idx = self._index()
            idx.setdefault('months', {})[month] = [_summary(v) for v in items]
            storage.save('roster_index', self._path('index'), idx)
        return _summary(entry)

    def delete(self, month: str, version: str) -> bool:
        if not valid_month(month):
            return False
        with self._lock:
            path = self._path(month)
            doc = storage.load('roster:' + month, path) or {}
            items = list(doc.get('versions', []))
            keep = [v for v in items if v.get('id') != version]
            if len(keep) == len(items):
                return False
            storage.save('roster:' + month, path, {'month': month, 'versions': keep})
            idx = self._index()
            if keep:
                idx.setdefault('months', {})[month] = [_summary(v) for v in keep]
            else:
                idx.get('months', {}).pop(month, None)
            storage.save('roster_index', self._path('index'), idx)
        return True
