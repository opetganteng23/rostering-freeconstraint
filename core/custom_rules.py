"""
Aturan tambahan (custom rule) yang ditulis admin dalam bahasa bebas.

ALUR
----
1. Admin menulis aturan dalam teks biasa di web.
2. `core/rule_translator.py` meminta Claude menerjemahkan teks itu SEKALI
   menjadi satu atau beberapa aturan TERSTRUKTUR (pola di bawah).
3. Admin memeriksa hasil terjemahan lalu mengaktifkannya. Aturan disimpan
   di file JSON (`RulesStore`) sehingga berlaku untuk semua proses
   berikutnya, bukan hanya satu kali optimasi.
4. Saat optimasi, `ConstraintEvaluator` memanggil `evaluate_custom_rules()`
   untuk menghitung pelanggaran. Bagian ini murni Python dan TIDAK pernah
   memanggil Claude, sehingga cepat dan hasilnya deterministik.

POLA ATURAN (template)
----------------------
  max_count          Maks N hari dengan kode tertentu per personel per periode
  min_count          Min N hari dengan kode tertentu per personel per periode
  max_consecutive    Maks N hari berturut-turut dengan kode tertentu
  forbidden_sequence Urutan kode pada hari berurutan yang dilarang
  forbid             Personel/hari tertentu tidak boleh mendapat kode tertentu
  require            Personel/hari tertentu wajib mendapat kode tertentu
  staffing_min       Min N personel pada setiap shift (yang cocok) per hari
  staffing_max       Maks N personel pada setiap shift (yang cocok) per hari
  fairness_spread    Selisih jumlah (kode tertentu) antar personel maks N
  max_hours          Maks N jam kerja (shift tertentu) per personel per periode

KODE yang dapat dipakai pada `codes` / `sequence`
  ID shift (S1, S2, ...), WORK (shift apa pun), NIGHT (shift malam),
  DAY (shift non-malam), OFF (libur biasa), NONWORK (libur/cuti/izin/
  diklat/sakit), LEAVE, PERMIT, TRAINING, SICK.
"""

import json
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple


# ==================================================================
# DEFINISI POLA
# ==================================================================

TEMPLATES: Dict[str, str] = {
    'max_count':          'Maks N hari dengan kode tertentu per personel per periode',
    'min_count':          'Min N hari dengan kode tertentu per personel per periode',
    'max_consecutive':    'Maks N hari berturut-turut dengan kode tertentu',
    'forbidden_sequence': 'Urutan kode pada hari berurutan yang dilarang',
    'forbid':             'Personel/hari tertentu tidak boleh mendapat kode tertentu',
    'require':            'Personel/hari tertentu wajib mendapat kode tertentu',
    'staffing_min':       'Min N personel pada setiap shift yang cocok per hari',
    'staffing_max':       'Maks N personel pada setiap shift yang cocok per hari',
    'fairness_spread':    'Selisih jumlah antar personel maksimal N',
    'max_hours':          'Maks N jam kerja per personel per periode',
}

SPECIAL_CODES = ('WORK', 'NIGHT', 'DAY', 'OFF', 'NONWORK',
                 'LEAVE', 'PERMIT', 'TRAINING', 'SICK')

WEEKDAY_NAMES = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')

# Template yang wajib punya batas `max` / `min`
_NEEDS_MAX = ('max_count', 'max_consecutive', 'staffing_max',
              'fairness_spread', 'max_hours')
_NEEDS_MIN = ('min_count', 'staffing_min')

# Kunci pelanggaran di evaluator memakai awalan ini
KEY_PREFIX = 'custom:'

DEFAULT_WEIGHT = {'hard': 60.0, 'soft': 2.0}


class RuleError(ValueError):
    """Aturan terstruktur tidak valid."""


# ==================================================================
# VALIDASI
# ==================================================================

def _int_or_none(v, lo=None, hi=None, field=''):
    if v is None or v == '':
        return None
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        raise RuleError('%s harus berupa angka' % field)
    if lo is not None and n < lo:
        raise RuleError('%s minimal %d' % (field, lo))
    if hi is not None and n > hi:
        raise RuleError('%s maksimal %d' % (field, hi))
    return n


def _str_list(v) -> List[str]:
    if not v:
        return []
    if isinstance(v, str):
        v = [v]
    return [str(x).strip() for x in v if str(x).strip()]


def _code_list(v) -> List[str]:
    return [c.upper() for c in _str_list(v)]


def normalize_rule(raw: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validasi dan rapikan satu aturan terstruktur.

    Dipakai untuk keluaran Claude MAUPUN untuk data yang dikirim balik dari
    web, sehingga apa pun yang tersimpan selalu dalam bentuk yang aman
    dievaluasi.
    """
    if not isinstance(raw, dict):
        raise RuleError('Aturan harus berupa objek')

    template = str(raw.get('template') or '').strip()
    if template not in TEMPLATES:
        raise RuleError('Pola aturan tidak dikenal: %s' % template)

    kind = str(raw.get('kind') or 'hard').lower()
    if kind not in ('hard', 'soft'):
        raise RuleError('Jenis aturan harus hard atau soft')

    try:
        weight = float(raw.get('weight') or DEFAULT_WEIGHT[kind])
    except (TypeError, ValueError):
        weight = DEFAULT_WEIGHT[kind]
    weight = max(0.1, min(500.0, weight))

    rule = {
        'template':    template,
        'kind':        kind,
        'weight':      weight,
        'codes':       _code_list(raw.get('codes')),
        'sequence':    _code_list(raw.get('sequence')),
        'max':         _int_or_none(raw.get('max'), 0, 1000, 'Batas maksimum'),
        'min':         _int_or_none(raw.get('min'), 0, 1000, 'Batas minimum'),
        'period_days': _int_or_none(raw.get('period_days'), 1, 31, 'Periode'),
        'personnel':   _str_list(raw.get('personnel')),
        'sectors':     [s.upper() for s in _str_list(raw.get('sectors'))],
        'days':        sorted({d for d in (_int_or_none(x, 1, 31, 'Tanggal')
                                           for x in (raw.get('days') or []))
                               if d is not None}),
        'weekdays':    sorted({d for d in (_int_or_none(x, 0, 6, 'Hari')
                                           for x in (raw.get('weekdays') or []))
                               if d is not None}),
        'summary':     str(raw.get('summary') or '').strip(),
    }

    if template == 'forbidden_sequence':
        if len(rule['sequence']) < 2:
            raise RuleError('Urutan terlarang butuh minimal 2 kode')
    elif not rule['codes']:
        raise RuleError('Aturan belum menyebut shift/kode yang diatur')

    if template in _NEEDS_MAX and rule['max'] is None:
        raise RuleError('Aturan %s butuh batas maksimum' % template)
    if template in _NEEDS_MIN and rule['min'] is None:
        raise RuleError('Aturan %s butuh batas minimum' % template)

    for c in rule['codes'] + rule['sequence']:
        if c in SPECIAL_CODES:
            continue
        # ID shift bebas (S1, S2, ...) - cukup alfanumerik pendek
        if not (1 <= len(c) <= 12 and c.replace('_', '').isalnum()):
            raise RuleError('Kode tidak dikenal: %s' % c)

    if not rule['summary']:
        rule['summary'] = describe_rule(rule)
    return rule


def describe_rule(rule: Dict[str, Any]) -> str:
    """Kalimat ringkas (Bahasa Indonesia) dari aturan terstruktur."""
    t = rule['template']
    codes = '/'.join(rule.get('codes') or []) or '-'
    per = ('per %d hari' % rule['period_days']) if rule.get('period_days') else 'per periode roster'
    who = ('personel ' + ', '.join(rule['personnel'])) if rule.get('personnel') else 'setiap personel'
    if rule.get('sectors'):
        who += ' (sektor %s)' % ', '.join(rule['sectors'])
    when = []
    if rule.get('days'):
        when.append('tanggal ' + ', '.join(str(d) for d in rule['days']))
    if rule.get('weekdays'):
        when.append('hari ' + ', '.join(WEEKDAY_NAMES[d] for d in rule['weekdays']))
    when_s = (' pada ' + ' & '.join(when)) if when else ''

    if t == 'max_count':
        return '%s maks %d kali %s %s%s' % (who, rule['max'], codes, per, when_s)
    if t == 'min_count':
        return '%s min %d kali %s %s%s' % (who, rule['min'], codes, per, when_s)
    if t == 'max_consecutive':
        return '%s maks %d hari berturut %s' % (who, rule['max'], codes)
    if t == 'forbidden_sequence':
        return '%s tidak boleh urutan %s%s' % (who, ' -> '.join(rule['sequence']), when_s)
    if t == 'forbid':
        return '%s tidak boleh %s%s' % (who, codes, when_s)
    if t == 'require':
        return '%s wajib %s%s' % (who, codes, when_s)
    if t == 'staffing_min':
        return 'Min %d personel di tiap shift %s%s' % (rule['min'], codes, when_s)
    if t == 'staffing_max':
        return 'Maks %d personel di tiap shift %s%s' % (rule['max'], codes, when_s)
    if t == 'fairness_spread':
        return 'Selisih jumlah %s antar personel maks %d%s' % (codes, rule['max'], when_s)
    if t == 'max_hours':
        return '%s maks %d jam kerja %s %s' % (who, rule['max'], codes, per)
    return t


# ==================================================================
# EVALUASI (murni Python, dipanggil ribuan kali per optimasi)
# ==================================================================

def _code_matcher(tokens: List[str], sol) -> Callable[[str], bool]:
    """Bangun fungsi kode->bool untuk sekumpulan token."""
    from .constraints import NON_WORK, OFF, LEAVE, PERMIT, TRAINING, SICK

    shifts = sol.shifts()
    shift_ids = {s.id for s in shifts}
    night_ids = {s.id for s in shifts if s.is_night}
    accept = set()
    for t in tokens:
        if t == 'WORK':
            accept |= shift_ids
        elif t == 'NIGHT':
            accept |= night_ids
        elif t == 'DAY':
            accept |= (shift_ids - night_ids)
        elif t == 'OFF':
            accept.add(OFF)
        elif t == 'NONWORK':
            accept |= set(NON_WORK)
        elif t in ('LEAVE', 'PERMIT', 'TRAINING', 'SICK'):
            accept.add({'LEAVE': LEAVE, 'PERMIT': PERMIT,
                        'TRAINING': TRAINING, 'SICK': SICK}[t])
        elif t in shift_ids:
            accept.add(t)
    return accept.__contains__


def _expand_shift_ids(tokens: List[str], sol) -> List[str]:
    """Token -> daftar ID shift nyata (untuk aturan staffing per shift)."""
    shifts = sol.shifts()
    out = []
    for s in shifts:
        if (s.id in tokens or 'WORK' in tokens
                or ('NIGHT' in tokens and s.is_night)
                or ('DAY' in tokens and not s.is_night)):
            out.append(s.id)
    return out


def _person_filter(rule, personnel) -> List:
    names = {n.lower() for n in rule.get('personnel') or []}
    sectors = set(rule.get('sectors') or [])
    out = []
    for p in personnel:
        if names and p.id.lower() not in names and p.name.lower() not in names:
            continue
        if sectors and p.sector.upper() not in sectors:
            continue
        out.append(p)
    return out


def _day_ok(rule, d: int, first_weekday: int) -> bool:
    if rule.get('days') and (d + 1) not in rule['days']:
        return False
    if rule.get('weekdays') and ((first_weekday + d) % 7) not in rule['weekdays']:
        return False
    return True


def _windows(days: int, period: Optional[int]) -> List[Tuple[int, int]]:
    """Blok periode tidak tumpang tindih. Blok terakhir yang terpotong dibuang
    untuk aturan minimum (lihat pemanggil)."""
    if not period:
        return [(0, days)]
    return [(s, min(days, s + period)) for s in range(0, days, period)]


def evaluate_rule(rule: Dict[str, Any], sol, first_weekday: int = 0) -> int:
    """Jumlah pelanggaran satu aturan pada satu roster."""
    t = rule['template']
    days = sol.days
    people = _person_filter(rule, sol.personnel)
    if not people:
        return 0

    if t == 'forbidden_sequence':
        seq = [_code_matcher([tok], sol) for tok in rule['sequence']]
        L = len(seq)
        v = 0
        for p in people:
            sch = sol.roster[p.id]
            for d in range(days - L + 1):
                if not _day_ok(rule, d, first_weekday):
                    continue
                if all(seq[i](sch[d + i]) for i in range(L)):
                    v += 1
        return v

    if t in ('staffing_min', 'staffing_max'):
        v = 0
        for sid in _expand_shift_ids(rule['codes'], sol):
            for d in range(days):
                if not _day_ok(rule, d, first_weekday):
                    continue
                n = sum(1 for p in people if sol.roster[p.id][d] == sid)
                if t == 'staffing_min':
                    v += max(0, rule['min'] - n)
                else:
                    v += max(0, n - rule['max'])
        return v

    match = _code_matcher(rule['codes'], sol)

    if t in ('max_count', 'min_count'):
        v = 0
        period = rule.get('period_days')
        for p in people:
            sch = sol.roster[p.id]
            for (a, b) in _windows(days, period):
                if t == 'min_count' and period and (b - a) < period:
                    continue          # blok terpotong di akhir bulan
                n = sum(1 for d in range(a, b)
                        if _day_ok(rule, d, first_weekday) and match(sch[d]))
                if t == 'max_count':
                    v += max(0, n - rule['max'])
                else:
                    v += max(0, rule['min'] - n)
        return v

    if t == 'max_consecutive':
        v = 0
        for p in people:
            run = 0
            for code in sol.roster[p.id]:
                if match(code):
                    run += 1
                    if run > rule['max']:
                        v += 1
                else:
                    run = 0
        return v

    if t in ('forbid', 'require'):
        v = 0
        for p in people:
            sch = sol.roster[p.id]
            for d in range(days):
                if not _day_ok(rule, d, first_weekday):
                    continue
                if t == 'forbid' and match(sch[d]):
                    v += 1
                elif t == 'require' and not match(sch[d]) and not sol.is_locked(p.id, d):
                    v += 1
        return v

    if t == 'fairness_spread':
        if len(people) < 2:
            return 0
        counts = [sum(1 for d in range(days)
                      if _day_ok(rule, d, first_weekday) and match(sol.roster[p.id][d]))
                  for p in people]
        return max(0, (max(counts) - min(counts)) - rule['max'])

    if t == 'max_hours':
        smap = {s.id: s.duration() for s in sol.shifts()}
        v = 0
        for p in people:
            sch = sol.roster[p.id]
            for (a, b) in _windows(days, rule.get('period_days')):
                hours = sum(smap.get(sch[d], 0.0) for d in range(a, b)
                            if _day_ok(rule, d, first_weekday) and match(sch[d]))
                if hours > rule['max']:
                    v += int(-(-(hours - rule['max']) // 1))   # pembulatan ke atas
        return v

    return 0


def rule_key(rule: Dict[str, Any]) -> str:
    return KEY_PREFIX + str(rule.get('id') or 'tmp')


def soft_maximum(rule: Dict[str, Any], sol) -> int:
    """Batas atas kasar pelanggaran (untuk fitness mode 'paper')."""
    n_p = max(1, len(sol.personnel))
    n_d = max(1, sol.days)
    if rule['template'] in ('staffing_min', 'staffing_max'):
        return n_d * max(1, len(sol.shifts())) * max(1, rule.get('min') or rule.get('max') or 1)
    if rule['template'] == 'fairness_spread':
        return n_d
    return n_p * n_d


# ==================================================================
# PENYIMPANAN
# ==================================================================

class RulesStore:
    """
    Penyimpanan aturan di file JSON.

    Satu entri tersimpan:
      { id, text, rules: [aturan terstruktur], active, created_at,
        updated_at, created_by, interpretation }
    Satu teks admin dapat menghasilkan beberapa aturan terstruktur; semuanya
    aktif atau nonaktif bersama.
    """

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else data.get('rules', [])
        except (OSError, ValueError):
            return []

    def _write(self, items: List[Dict[str, Any]]):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'version': 1, 'rules': items}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._read()

    def get(self, rid: str) -> Optional[Dict[str, Any]]:
        return next((r for r in self.list() if r.get('id') == rid), None)

    def add(self, text: str, rules: List[Dict[str, Any]],
            interpretation: str = '', active: bool = True,
            created_by: str = '') -> Dict[str, Any]:
        rules = [normalize_rule(r) for r in rules]
        if not rules:
            raise RuleError('Tidak ada aturan terstruktur untuk disimpan')
        now = time.strftime('%Y-%m-%dT%H:%M:%S')
        entry = {
            'id':             uuid.uuid4().hex[:8],
            'text':           text.strip(),
            'interpretation': interpretation.strip(),
            'rules':          rules,
            'active':         bool(active),
            'created_at':     now,
            'updated_at':     now,
            'created_by':     created_by,
        }
        with self._lock:
            items = self._read()
            items.append(entry)
            self._write(items)
        return entry

    def update(self, rid: str, **changes) -> Optional[Dict[str, Any]]:
        with self._lock:
            items = self._read()
            for it in items:
                if it.get('id') != rid:
                    continue
                if 'rules' in changes:
                    it['rules'] = [normalize_rule(r) for r in changes['rules']]
                for k in ('text', 'interpretation'):
                    if k in changes and changes[k] is not None:
                        it[k] = str(changes[k]).strip()
                if 'active' in changes:
                    it['active'] = bool(changes['active'])
                it['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
                self._write(items)
                return it
        return None

    def delete(self, rid: str) -> bool:
        with self._lock:
            items = self._read()
            keep = [r for r in items if r.get('id') != rid]
            if len(keep) == len(items):
                return False
            self._write(keep)
            return True

    def active_rules(self) -> List[Dict[str, Any]]:
        """Daftar aturan terstruktur yang aktif, masing-masing diberi id unik
        dan label (teks asli admin) untuk ditampilkan di hasil."""
        out = []
        for entry in self.list():
            if not entry.get('active'):
                continue
            for i, r in enumerate(entry.get('rules') or []):
                try:
                    rule = normalize_rule(r)
                except RuleError:
                    continue          # entri rusak dilewati, bukan menggagalkan job
                rule['id'] = '%s-%d' % (entry['id'], i + 1)
                rule['label'] = rule.get('summary') or entry.get('text', '')
                rule['source_text'] = entry.get('text', '')
                out.append(rule)
        return out
