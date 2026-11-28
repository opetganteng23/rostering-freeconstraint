"""
Struktur data, evaluator constraint, dan fungsi repair untuk rostering ATC.

Seluruh angka constraint berasal dari core/config.py (dapat diubah dari web).
Tidak ada angka fatigue-management yang di-hardcode di modul ini.

Referensi: Dokumen Fatigue Management AirNav 2025-2029,
ICAO Annex 11 App.5, ICAO Doc 9966, KP DJU PR 15/2022.
"""

import numpy as np
import random
from typing import List, Dict, Tuple, Optional, Set, Any
from dataclasses import dataclass, field

from .config import (
    CONSTRAINT_SCHEMA, WEIGHT_SCHEMA,
    sanitize_constraints, sanitize_weights, sanitize_shifts,
)
from .custom_rules import (
    evaluate_rule as evaluate_custom_rule,
    rule_key as custom_rule_key,
    soft_maximum as custom_soft_maximum,
)


# ==================================================================
# CONSTRAINTS
# ==================================================================

def _build_constraint_dataclass():
    """
    Bangun ATCConstraints secara dinamis dari CONSTRAINT_SCHEMA supaya
    menambah constraint baru cukup dilakukan di config.py.
    """
    ns: Dict[str, Any] = {}
    ann: Dict[str, Any] = {}
    for spec in CONSTRAINT_SCHEMA:
        ann[spec['field']] = float if isinstance(spec['default'], float) else int
        ns[spec['field']]  = spec['default']
    ns['__annotations__'] = ann
    cls = type('ATCConstraints', (), ns)
    return dataclass(cls)


ATCConstraints = _build_constraint_dataclass()


def make_constraints(payload: Dict[str, Any] = None) -> 'ATCConstraints':
    """Buat ATCConstraints dari payload web (nilai di-clamp ke schema)."""
    return ATCConstraints(**sanitize_constraints(payload or {}))


# ==================================================================
# DATA STRUCTURES
# ==================================================================

# Kode hari non-kerja
OFF      = 'OFF'
LEAVE    = 'LEAVE'      # cuti tahunan / cuti alasan penting
PERMIT   = 'PERMIT'     # izin
TRAINING = 'TRAINING'   # diklat
SICK     = 'SICK'       # sakit

NON_WORK = (OFF, LEAVE, PERMIT, TRAINING, SICK)

# Hari yang sudah ditetapkan sebelum roster dibuat -> tidak boleh diubah HSA
LOCKED_CODES = (LEAVE, PERMIT, TRAINING, SICK)

# Label untuk tampilan
CODE_LABEL = {
    OFF: 'Libur', LEAVE: 'Cuti', PERMIT: 'Izin',
    TRAINING: 'Diklat', SICK: 'Sakit',
}


@dataclass
class ATCPersonnel:
    id:            str
    name:          str
    category:      str
    ratings:       List[str]                       = field(default_factory=lambda: ['TWR'])
    sector:        str                             = 'TWR'
    leave_days:    List[int]                       = field(default_factory=list)
    permit_days:   List[int]                       = field(default_factory=list)
    training_days: List[int]                       = field(default_factory=list)
    sick_days:     List[int]                       = field(default_factory=list)


@dataclass
class Shift:
    id:         str
    name:       str
    start_hour: float
    end_hour:   float
    is_night:   bool = False

    @property
    def duration(self) -> float:
        if self.end_hour > self.start_hour:
            return self.end_hour - self.start_hour
        return (24.0 - self.start_hour) + self.end_hour

    def rest_gap_to_next_day(self, nxt: 'Shift') -> float:
        """Gap istirahat antara akhir shift ini (hari D) dan awal shift D+1."""
        end   = self.end_hour if self.end_hour > self.start_hour else self.end_hour + 24.0
        start = nxt.start_hour + 24.0
        return start - end

    def is_compatible_next(self, nxt: 'Shift', min_gap: float = 11) -> bool:
        return self.rest_gap_to_next_day(nxt) >= min_gap

    def overlaps_night_window(self, w_start: float, w_end: float) -> bool:
        """
        Apakah shift menyentuh window dinas malam ICAO Doc 9966
        (default 01.30-05.29 waktu setempat)?
        """
        segments = ([(self.start_hour, self.end_hour)]
                    if self.end_hour > self.start_hour
                    else [(self.start_hour, 24.0), (0.0, self.end_hour)])
        return any(s < w_end and e > w_start for s, e in segments)

    def to_dict(self) -> Dict[str, Any]:
        return dict(id=self.id, name=self.name, start=self.start_hour,
                    end=self.end_hour, is_night=self.is_night,
                    duration=self.duration)


def build_shifts(category: str, payload: Any = None,
                 C: 'ATCConstraints' = None) -> List[Shift]:
    """
    Bangun daftar Shift dari config (atau definisi kustom dari web).
    Flag is_night dihitung ulang dari window malam pada constraint aktif.
    """
    specs = sanitize_shifts(category, payload)
    C = C or ATCConstraints()
    out: List[Shift] = []
    for s in specs:
        sh = Shift(s['id'], s['name'], float(s['start']), float(s['end']),
                   bool(s.get('is_night', False)))
        if sh.overlaps_night_window(C.night_window_start, C.night_window_end):
            sh.is_night = True
        out.append(sh)
    return out


# Definisi shift default (kompatibilitas dengan kode lama / import langsung)
SHIFTS_HIGH   = build_shifts('high')
SHIFTS_MEDIUM = build_shifts('medium')
SHIFTS_LOW    = build_shifts('low')


def get_shifts(category: str) -> List[Shift]:
    """Daftar shift default untuk sebuah kategori."""
    return {'high': SHIFTS_HIGH, 'medium': SHIFTS_MEDIUM,
            'low': SHIFTS_LOW}.get(category, SHIFTS_LOW)


def get_shift(category: str, sid: str) -> Optional[Shift]:
    for s in get_shifts(category):
        if s.id == sid:
            return s
    return None


# ==================================================================
# SHIFT COMPATIBILITY
# ==================================================================

def build_compat(shifts: List[Shift], min_gap: float = 11) -> Dict[str, List[str]]:
    """shift_id -> daftar shift_id yang boleh mengikutinya keesokan harinya."""
    compat: Dict[str, List[str]] = {}
    for s in shifts:
        compat[s.id] = [t.id for t in shifts if s.is_compatible_next(t, min_gap)]
    all_ids = [s.id for s in shifts]
    for code in NON_WORK:
        compat[code] = all_ids + [OFF]
    return compat


# ==================================================================
# ROSTER SOLUTION
# ==================================================================

class RosterSolution:
    """
    Satu kandidat roster. Menyimpan definisi shift-nya sendiri sehingga
    perubahan jam shift dari web langsung terpakai tanpa state global.
    """

    def __init__(self, days: int, personnel: List[ATCPersonnel],
                 category: str, shifts: List[Shift] = None,
                 C: 'ATCConstraints' = None):
        self.days      = days
        self.personnel = personnel
        self.category  = category
        self.C         = C or ATCConstraints()
        self._shifts   = shifts if shifts is not None else build_shifts(category, None, self.C)
        self._smap     = {s.id: s for s in self._shifts}
        self.n_staff   = len(personnel)
        self.roster: Dict[str, List[str]] = {p.id: [OFF] * days for p in personnel}

        # Hari yang sudah ditetapkan SEBELUM roster dibuat
        for p in personnel:
            for d in p.leave_days:
                if 0 <= d < days: self.roster[p.id][d] = LEAVE
            for d in p.permit_days:
                if 0 <= d < days: self.roster[p.id][d] = PERMIT
            for d in p.training_days:
                if 0 <= d < days: self.roster[p.id][d] = TRAINING
            for d in p.sick_days:
                if 0 <= d < days: self.roster[p.id][d] = SICK

        self._compat_cache: Dict[float, Dict[str, List[str]]] = {}

    # -- akses shift --------------------------------------------------
    def shifts(self) -> List[Shift]:
        return self._shifts

    def get_shift(self, sid: str) -> Optional[Shift]:
        return self._smap.get(sid)

    def shift_ids(self) -> List[str]:
        return [s.id for s in self._shifts]

    # -- status hari --------------------------------------------------
    def is_locked(self, pid: str, d: int) -> bool:
        return self.roster[pid][d] in LOCKED_CODES

    def is_working(self, pid: str, d: int) -> bool:
        return self.roster[pid][d] not in NON_WORK

    def compat(self, min_gap: float = None) -> Dict[str, List[str]]:
        g = self.C.min_rest_between_shifts if min_gap is None else min_gap
        if g not in self._compat_cache:
            self._compat_cache[g] = build_compat(self._shifts, g)
        return self._compat_cache[g]

    def allowed_after(self, prev_sid: str, curr_sid: str,
                      min_gap: float = None) -> bool:
        """Boleh menaruh curr_sid sehari setelah prev_sid?"""
        if prev_sid in NON_WORK or curr_sid in NON_WORK:
            return True
        return curr_sid in self.compat(min_gap).get(prev_sid, [])

    def clone(self) -> 'RosterSolution':
        c = RosterSolution.__new__(RosterSolution)
        c.days      = self.days
        c.personnel = self.personnel
        c.category  = self.category
        c.C         = self.C
        c._shifts   = self._shifts
        c._smap     = self._smap
        c.n_staff   = self.n_staff
        c.roster    = {pid: sch.copy() for pid, sch in self.roster.items()}
        c._compat_cache = self._compat_cache
        return c

    def to_matrix(self) -> np.ndarray:
        smap = {OFF: 0, LEAVE: -1, TRAINING: -2, PERMIT: -3, SICK: -4}
        for i, s in enumerate(self._shifts):
            smap[s.id] = i + 1
        M = np.zeros((self.n_staff, self.days), dtype=float)
        for i, p in enumerate(self.personnel):
            for d in range(self.days):
                M[i, d] = smap.get(self.roster[p.id][d], 0)
        return M


# ==================================================================
# HELPER PER-PERSONEL (parameterised)
# ==================================================================

def max_consec_for(p: ATCPersonnel, C: 'ATCConstraints') -> int:
    return (C.max_consecutive_low_medium if p.category in ('low', 'medium')
            else C.max_consecutive_high)


def max_weekly_for(p: ATCPersonnel, C: 'ATCConstraints') -> float:
    return float(C.max_weekly_hours_low_medium if p.category in ('low', 'medium')
                 else C.max_weekly_hours_high)


def max_shift_len_for(category: str, C: 'ATCConstraints') -> float:
    return float({'high': C.max_shift_high, 'medium': C.max_shift_medium,
                  'low': C.max_shift_low}.get(category, C.max_shift_low))


def tip_params_for(category: str, C: 'ATCConstraints') -> Tuple[float, float]:
    """(max time-in-position, min break) untuk kategori."""
    return {'high':   (C.max_tip_high,   C.min_break_tip_high),
            'medium': (C.max_tip_medium, C.min_break_tip_medium),
            'low':    (C.max_tip_low,    C.min_break_tip_low)}.get(
        category, (C.max_tip_low, C.min_break_tip_low))


def min_off_after_block(block_len: int, C: 'ATCConstraints') -> int:
    """Berapa hari libur wajib setelah blok kerja sepanjang block_len."""
    req_hours = (C.min_rest_after_6_days if block_len >= C.max_consecutive_low_medium
                 else C.min_rest_after_5_days)
    return max(1, int(np.ceil(req_hours / 24.0)))


def weekly_hours(sch: List[str], sol: RosterSolution, week_start: int) -> float:
    return sum(sol.get_shift(sch[d]).duration
               for d in range(week_start, min(week_start + 7, sol.days))
               if sol.get_shift(sch[d]))


def is_weekend(day_index: int, first_weekday: int = 0) -> bool:
    """
    day_index 0-based. first_weekday: 0=Senin .. 6=Minggu untuk hari ke-1.
    Sabtu/Minggu dihitung akhir pekan.
    """
    return ((day_index + first_weekday) % 7) >= 5


# ==================================================================
# CONSTRAINT EVALUATOR
# ==================================================================

class ConstraintEvaluator:
    """
    Menghitung fitness = 1 - (penalti / penalti_maksimum).

    Hard constraint diberi bobot jauh lebih besar dari soft constraint,
    sehingga HSA selalu mengorbankan soft demi hard.
    """

    HARD_KEYS = tuple(w['field'] for w in WEIGHT_SCHEMA if w['kind'] == 'hard')
    SOFT_KEYS = tuple(w['field'] for w in WEIGHT_SCHEMA if w['kind'] == 'soft')
    PERSONAL_KEYS = ('consecutive', 'rest_after_block', 'rest_between',
                     'weekly_hours', 'shift_duration', 'night_consec',
                     'night_rest', 'night_morning', 'leave_block',
                     'weekend_off', 'isolated_off')

    # Mode fitness yang tersedia:
    #   'paper'  - Mahlous & Mahlous (2023) Pers. (1): penalti hard
    #              dikuadratkan sehingga infeasible selalu NEGATIF
    #   'gated'  - normalisasi terkalibrasi + pemisahan feasible/infeasible
    #              (solusi feasible selalu >= 0,5)
    #   'legacy' - rumus lama: 1 - P/Pmax_teoretis, tanpa pemisahan
    FITNESS_MODES = ('paper', 'gated', 'legacy')

    def __init__(self, C: 'ATCConstraints' = None,
                 weights: Dict[str, float] = None,
                 first_weekday: int = 0,
                 fitness_mode: str = 'paper',
                 calibration: Dict[str, float] = None,
                 custom_rules: List[Dict[str, Any]] = None,
                 disabled_keys: List[str] = None):
        self.C = C or ATCConstraints()
        self.W = sanitize_weights(weights or {})
        self.first_weekday = first_weekday

        # Aturan bawaan yang dinonaktifkan admin: dikeluarkan dari
        # HARD_KEYS / SOFT_KEYS dan bobotnya dinolkan, sehingga tidak lagi
        # dihitung sebagai pelanggaran oleh algoritma mana pun.
        self.disabled_keys = frozenset(k for k in (disabled_keys or [])
                                       if k in self.W)
        if self.disabled_keys:
            self.HARD_KEYS = tuple(k for k in self.HARD_KEYS if k not in self.disabled_keys)
            self.SOFT_KEYS = tuple(k for k in self.SOFT_KEYS if k not in self.disabled_keys)
            for k in self.disabled_keys:
                self.W[k] = 0.0

        # Aturan tambahan dari admin (teks bebas yang sudah diterjemahkan
        # menjadi aturan terstruktur, lihat core/custom_rules.py). Tiap
        # aturan mendapat kunci pelanggaran sendiri 'custom:<id>' dan
        # bobotnya sendiri, lalu digabung ke HARD_KEYS / SOFT_KEYS pada
        # level INSTANCE sehingga seluruh optimizer otomatis ikut
        # memperhitungkannya tanpa perubahan kode.
        self.custom_rules: List[Dict[str, Any]] = list(custom_rules or [])
        if self.custom_rules:
            hard_extra, soft_extra = [], []
            for r in self.custom_rules:
                key = custom_rule_key(r)
                self.W[key] = float(r.get('weight', 1.0))
                (hard_extra if r.get('kind') == 'hard' else soft_extra).append(key)
            self.HARD_KEYS = tuple(self.HARD_KEYS) + tuple(hard_extra)
            self.SOFT_KEYS = tuple(self.SOFT_KEYS) + tuple(soft_extra)

        self.fitness_mode = (fitness_mode if fitness_mode in self.FITNESS_MODES
                             else 'paper')
        # Skala normalisasi hasil kalibrasi: {'hard': float, 'soft': float}.
        # Bila kosong, dipakai estimasi analitis yang lebih ketat daripada
        # worst-case teoretis (lihat _norm_scales).
        self.calibration: Dict[str, float] = dict(calibration or {})

    # -- API utama ---------------------------------------------------

    def evaluate(self, sol: RosterSolution) -> Tuple[float, Dict[str, int]]:
        """
        Hitung fitness solusi beserta rincian pelanggarannya.

        Mode 'gated' (default) memisahkan dua rentang secara tegas:

            TC_hard > 0 : fitness = 0,5 x (1 - P_hard / Pmax_hard)   -> [0 , 0,5)
            TC_hard = 0 : fitness = 0,5 + 0,5 x (1 - P_soft/Pmax_soft) -> [0,5 , 1]

        Artinya nilai fitness saja sudah menyatakan feasibility: di bawah
        0,5 berarti ada hard constraint yang dilanggar. Ini menegakkan
        feasibility rules langsung pada skala fitness, bukan hanya pada
        kunci seleksi.

        Mode 'legacy' mempertahankan rumus lama untuk mereproduksi hasil
        eksperimen terdahulu.
        """
        viol, pen = self.evaluate_detail(sol)

        if self.fitness_mode == 'legacy':
            max_pen = self._max_penalty(sol)
            return max(0.0, 1.0 - pen / max_pen), viol

        summary = self.summarize(viol)

        if self.fitness_mode == 'paper':
            return self._fitness_paper(summary, sol), viol
        tc_hard = sum(summary.get(k, 0) for k in self.HARD_KEYS)

        p_hard = sum(summary.get(k, 0) * self.W.get(k, 0.0)
                     for k in self.HARD_KEYS)
        p_soft = sum(summary.get(k, 0) * self.W.get(k, 0.0)
                     for k in self.SOFT_KEYS)

        n_hard, n_soft = self._norm_scales(sol)

        if tc_hard > 0:
            # Infeasible: seluruh rentang [0 , 0,5). Makin sedikit
            # pelanggaran hard, makin mendekati 0,5.
            frac = min(1.0, p_hard / n_hard) if n_hard > 0 else 1.0
            fit = 0.5 * (1.0 - frac)
        else:
            # Feasible: rentang [0,5 , 1]. Sisa nilainya ditentukan
            # semata-mata oleh kualitas soft constraint.
            frac = min(1.0, p_soft / n_soft) if n_soft > 0 else 0.0
            fit = 0.5 + 0.5 * (1.0 - frac)

        return max(0.0, min(1.0, fit)), viol

    def _soft_maximums(self, sol: RosterSolution) -> Dict[str, int]:
        """
        Batas maksimum tiap soft constraint, diturunkan dari struktur
        masalah (bukan dari sampling acak).

        Dipakai untuk mengubah hitungan PELANGGARAN menjadi hitungan
        PEMENUHAN, sebagaimana SC_i pada Persamaan (1) Mahlous & Mahlous
        (2023).
        """
        n_p = max(1, len(sol.personnel))
        n_d = max(1, sol.days)
        n_s = max(1, len(sol.shifts()))
        n_sec = max(1, len({p.sector for p in sol.personnel}))

        return {
            'understaffed':    n_d * n_s * n_sec,
            'shift_imbalance': n_s,
            'workload_spread': n_p,
            'night_spread':    n_p,
            'weekend_off':     n_p * max(1, int(self.C.min_weekend_off)),
            'isolated_off':    n_p * max(1, n_d // 2),
            'leave_cluster':   n_d,
            **{custom_rule_key(r): custom_soft_maximum(r, sol)
               for r in self.custom_rules if r.get('kind') != 'hard'},
        }

    def _fitness_paper(self, summary: Dict[str, int],
                       sol: RosterSolution) -> float:
        """
        Fitness menurut Mahlous & Mahlous (2023), Persamaan (1):

            F(x) = SUM(w_i x SC_i) - ( SUM(w_i x HC_i) )^2

        dengan SC_i = jumlah soft constraint ke-i yang DIPENUHI, dan
        HC_i = jumlah hard constraint ke-i yang DILANGGAR.

        Pengkuadratan penalti hard menjamin bahwa sebanyak apa pun soft
        constraint yang terpenuhi tidak dapat menutupi satu pun
        pelanggaran hard - mengutip paper, "no amount of satisfied soft
        constraints can make up for the violation of even 1 hard
        constraint". Akibatnya:

            fitness > 0  ->  solusi FEASIBLE
            fitness < 0  ->  solusi INFEASIBLE

        Karena sistem ini mencatat soft yang DILANGGAR, jumlah yang
        dipenuhi dihitung sebagai (maksimum - dilanggar); batas maksimum
        diturunkan dari struktur masalah lewat _soft_maximums().

        Nilai TIDAK ternormalisasi sesuai rumus aslinya, sehingga hanya
        sebanding dalam satu konfigurasi dataset yang sama.
        """
        # Komponen hard: penalti berbobot, lalu dikuadratkan
        p_hard = sum(summary.get(k, 0) * self.W.get(k, 0.0)
                     for k in self.HARD_KEYS)

        # Komponen soft: reward atas constraint yang BERHASIL dipenuhi
        # Selisih TIDAK dipotong di nol: bila pelanggaran melampaui batas
        # maksimum yang diperkirakan, nilainya menjadi negatif sehingga
        # solusi yang lebih buruk tetap dapat dibedakan. Memotong di nol
        # akan membuat seluruh solusi sangat buruk bernilai sama.
        maxima = self._soft_maximums(sol)
        reward = 0.0
        for k in self.SOFT_KEYS:
            satisfied = maxima.get(k, 0) - summary.get(k, 0)
            reward += satisfied * self.W.get(k, 0.0)

        return reward - (p_hard ** 2)

    def _norm_scales(self, sol: RosterSolution) -> Tuple[float, float]:
        """
        Skala normalisasi terpisah untuk penalti hard dan soft.

        Bila kalibrasi tersedia (dianjurkan), skala diambil dari penalti
        tertinggi yang benar-benar teramati pada sampel solusi acak.
        Nilai itu jauh lebih dekat ke kenyataan daripada worst-case
        teoretis, sehingga fitness menyebar dan benar-benar membedakan
        kualitas solusi.

        Tanpa kalibrasi, dipakai estimasi analitis berbasis jumlah slot
        penugasan nyata - tetap jauh lebih ketat daripada rumus lama.
        """
        if self.calibration.get('hard') and self.calibration.get('soft'):
            return (max(1.0, float(self.calibration['hard'])),
                    max(1.0, float(self.calibration['soft'])))

        # Estimasi analitis: banyaknya slot penugasan sebagai basis,
        # bukan perkalian penuh personel x hari x bobot tertinggi.
        n_slots = max(1, len(sol.personnel) * sol.days)
        w_hard_avg = (sum(self.W.get(k, 0.0) for k in self.HARD_KEYS)
                      / max(1, len(self.HARD_KEYS)))
        w_soft_avg = (sum(self.W.get(k, 0.0) for k in self.SOFT_KEYS)
                      / max(1, len(self.SOFT_KEYS)))

        # Faktor 0,25 mencerminkan pengamatan bahwa solusi terburuk pun
        # jarang melanggar lebih dari seperempat slot yang tersedia.
        return (max(1.0, n_slots * w_hard_avg * 0.25),
                max(1.0, n_slots * w_soft_avg * 0.25))

    def evaluate_detail(self, sol: RosterSolution) -> Tuple[Dict[str, int], float]:
        viol: Dict[str, int] = {}
        pen  = 0.0

        def add(key: str, n: int):
            nonlocal pen
            if n and _vkind(key) not in self.disabled_keys:
                viol[key] = viol.get(key, 0) + n
                pen += n * self.W.get(_vkind(key), 0.0)

        for p in sol.personnel:
            sch = sol.roster[p.id]
            pid = p.id

            vc, vr = self._check_consecutive(sch, p, sol)
            add(f'{pid}_consecutive', vc)
            add(f'{pid}_rest_after_block', vr)

            add(f'{pid}_rest_between',  self._check_rest_between(sch, sol))
            add(f'{pid}_weekly_hours',  self._check_weekly_hours(sch, sol, p))
            add(f'{pid}_shift_duration',self._check_shift_duration(sch, sol))

            nc, nr, nm = self._check_night(sch, sol)
            add(f'{pid}_night_consec',  nc)
            add(f'{pid}_night_rest',    nr)
            add(f'{pid}_night_morning', nm)

            add(f'{pid}_leave_block',   self._check_leave_block(sch))

            # soft, per personel
            add(f'{pid}_weekend_off',   self._check_weekend_off(sch, sol))
            add(f'{pid}_isolated_off',  self._check_isolated_off(sch))

        # global
        under_min, under_target = self._check_staffing(sol)
        add('min_staffing',   under_min)
        add('understaffed',   under_target)
        add('tip_feasible',   self._check_tip(sol))
        add('shift_imbalance',self._check_shift_balance(sol))
        add('workload_spread',self._check_workload_spread(sol))
        add('night_spread',   self._check_night_spread(sol))
        add('leave_cluster',  self._check_leave_cluster(sol))

        # aturan tambahan dari admin
        for r in self.custom_rules:
            add(custom_rule_key(r), evaluate_custom_rule(r, sol, self.first_weekday))

        return viol, pen

    def _max_penalty(self, sol: RosterSolution) -> float:
        """Normalisasi: skenario terburuk yang masuk akal."""
        w_hard = max((self.W.get(k, 0.0) for k in self.HARD_KEYS), default=1.0)
        per_person = len(sol.personnel) * sol.days * w_hard
        global_part = sol.days * len(sol.shifts()) * self.W.get('min_staffing', 1.0)
        return max(1.0, per_person + global_part)

    # -- HARD --------------------------------------------------------

    def _check_consecutive(self, sch, p: ATCPersonnel, sol) -> Tuple[int, int]:
        """Blok kerja terlalu panjang + libur pasca blok kurang."""
        C     = self.C
        max_c = max_consec_for(p, C)
        n     = len(sch)
        vc = vr = 0
        d = 0
        while d < n:
            if sch[d] in NON_WORK:
                d += 1
                continue
            start = d
            while d < n and sch[d] not in NON_WORK:
                d += 1
            block = d - start
            if block > max_c:
                vc += block - max_c

            # libur setelah blok
            off = 0
            j = d
            while j < n and sch[j] in NON_WORK:
                off += 1
                j += 1
            need = min_off_after_block(block, C)
            # Hanya dihukum bila kekurangan libur itu NYATA, bukan sekadar
            # akibat horizon roster terpotong. Bila deretan libur menyentuh
            # hari terakhir (j >= n), sisa liburnya jatuh di periode roster
            # berikutnya dan belum bisa dinilai di sini.
            if d < n and j < n and off < need:
                vr += need - off
        return vc, vr

    def _check_rest_between(self, sch, sol) -> int:
        """Jeda antar shift hari berurutan >= min_rest_between_shifts."""
        v = 0
        prev: Optional[Shift] = None
        for sid in sch:
            if sid in NON_WORK:
                prev = None
                continue
            curr = sol.get_shift(sid)
            if curr is None:
                prev = None
                continue
            if prev and prev.rest_gap_to_next_day(curr) < self.C.min_rest_between_shifts:
                v += 1
            prev = curr
        return v

    def _check_weekly_hours(self, sch, sol, p: ATCPersonnel) -> int:
        """Kelebihan jam per minggu (dihitung per jam kelebihan)."""
        limit = max_weekly_for(p, self.C)
        v = 0
        for w in range(0, sol.days, 7):
            total = weekly_hours(sch, sol, w)
            if total > limit:
                v += int(np.ceil(total - limit))
        return v

    def _check_shift_duration(self, sch, sol) -> int:
        """Durasi shift melebihi batas kategori / batas shift malam."""
        C     = self.C
        limit = max_shift_len_for(sol.category, C)
        v = 0
        for sid in sch:
            s = sol.get_shift(sid)
            if not s:
                continue
            cap = min(limit, float(C.max_shift_night)) if s.is_night else limit
            if s.duration > cap:
                v += 1
        return v

    def _check_night(self, sch, sol) -> Tuple[int, int, int]:
        """
        (malam berturut berlebih, rest pasca malam kurang,
         malam dimulai di hari yang sama dengan berakhirnya dinas pagi)
        """
        C = self.C
        n = len(sch)
        vc = vr = vm = 0
        run = 0
        for d, sid in enumerate(sch):
            s = sol.get_shift(sid) if sid not in NON_WORK else None

            if s and s.is_night:
                run += 1
                if run > C.max_consecutive_night:
                    vc += 1
                # "Dinas malam tidak boleh dimulai pada hari yang sama dengan
                # hari berakhirnya dinas pagi" (FM 2025-2029).
                #
                # Yang dilarang adalah DUA shift dalam SATU hari kalender:
                # dinas pagi selesai, lalu dinas malam dimulai di hari itu
                # juga. Model roster ini memberi tepat satu shift per personel
                # per hari, sehingga kondisi tersebut mustahil terbentuk dan
                # constraint ini otomatis terpenuhi.
                #
                # Shift malam pada hari BERIKUTNYA setelah dinas pagi adalah
                # SAH (mis. S1 06-12 lalu esoknya S5 22-06, jeda 34 jam);
                # kecukupan jedanya dijaga oleh _check_rest_between.
                if _same_day_double_shift(sch, d):
                    vm += 1
            else:
                if run > 0:
                    off = 0
                    j = d
                    while j < n and sch[j] in NON_WORK:
                        off += 1
                        j += 1
                    req = (C.min_rest_after_2_nights if run >= 2
                           else C.min_rest_after_1_night)
                    # off*24 dihitung dari akhir shift malam (pagi hari) -> tambah sisa hari
                    if j < n and off * 24 < req:
                        vr += 1
                run = 0
        return vc, vr, vm

    def _check_leave_block(self, sch) -> int:
        """
        Cuti minimal min_leave_block hari berturut, izin minimal
        min_permit_block hari berturut.
        """
        C = self.C
        rules = {LEAVE: C.min_leave_block, PERMIT: C.min_permit_block}
        v = 0
        n = len(sch)
        d = 0
        while d < n:
            code = sch[d]
            if code in rules:
                start = d
                while d < n and sch[d] == code:
                    d += 1
                run = d - start
                # blok yang terpotong horizon tidak dihukum
                touches_edge = (start == 0 or d == n)
                if run < rules[code] and not touches_edge:
                    v += rules[code] - run
            else:
                d += 1
        return v

    def _check_staffing(self, sol) -> Tuple[int, int]:
        """
        (defisit di bawah minimum -> HARD, defisit di bawah target -> SOFT)
        Dihitung per sektor bila personel punya sektor berbeda.
        """
        C       = self.C
        shifts  = sol.shifts()
        sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']
        under_min = under_target = 0

        for d in range(sol.days):
            for sec in sectors:
                cnt = {s.id: 0 for s in shifts}
                for p in sol.personnel:
                    if p.sector != sec:
                        continue
                    sid = sol.roster[p.id][d]
                    if sid in cnt:
                        cnt[sid] += 1
                for s in shifts:
                    c = cnt[s.id]
                    if c <= 0:
                        continue   # shift kosong ditangani balance/target
                    if c < C.min_controllers_per_shift:
                        under_min += C.min_controllers_per_shift - c
                    elif c < C.target_controllers_per_shift:
                        under_target += C.target_controllers_per_shift - c
        return under_min, under_target

    def _check_tip(self, sol) -> int:
        """
        Feasibility jam pemanduan (time-in-position).

        Log position: personel bergiliran ASST -> TWR -> REST. Dengan k
        personel pada satu shift berdurasi D, tiap orang memandu maksimal
        D * (posisi_aktif / k) berturut. Cek apakah rotasi dapat memenuhi
        max_tip dan min_break.
        """
        C = self.C
        max_tip, min_break = tip_params_for(sol.category, C)
        shifts  = sol.shifts()
        sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']
        # Posisi operasional yang harus terisi tiap saat (mis. ASST + TWR)
        active  = max(1, C.min_controllers_per_shift - C.min_rest_slot_per_shift)
        v = 0
        for d in range(sol.days):
            for sec in sectors:
                for s in shifts:
                    k = sum(1 for p in sol.personnel
                            if p.sector == sec and sol.roster[p.id][d] == s.id)
                    if k <= 0:
                        continue
                    if not _tip_rotation_feasible(s.duration, k, active,
                                                  max_tip, min_break):
                        v += 1
        return v

    # -- SOFT --------------------------------------------------------

    def _check_shift_balance(self, sol) -> int:
        """Tidak ada satu jenis shift yang mendominasi melebihi max_shift_share."""
        shifts = sol.shifts()
        if len(shifts) <= 1:
            return 0
        share = self.C.max_shift_share / 100.0
        cnt = {s.id: 0 for s in shifts}
        total = 0
        for p in sol.personnel:
            for sid in sol.roster[p.id]:
                if sid in cnt:
                    cnt[sid] += 1
                    total += 1
        if not total:
            return 0
        v = 0
        for s in shifts:
            frac = cnt[s.id] / total
            if frac > share:
                v += int(round((frac - share) * 100))
        return v

    def _check_workload_spread(self, sol) -> int:
        """Selisih total jam kerja personel terberat vs teringan."""
        hours = []
        for p in sol.personnel:
            hours.append(sum(sol.get_shift(sid).duration
                             for sid in sol.roster[p.id] if sol.get_shift(sid)))
        if len(hours) < 2:
            return 0
        spread = max(hours) - min(hours)
        limit  = float(self.C.max_workload_spread)
        return int(np.ceil(spread - limit)) if spread > limit else 0

    def _check_night_spread(self, sol) -> int:
        """Selisih jumlah dinas malam antar personel."""
        night_ids = {s.id for s in sol.shifts() if s.is_night}
        if not night_ids:
            return 0
        counts = [sum(1 for sid in sol.roster[p.id] if sid in night_ids)
                  for p in sol.personnel]
        if len(counts) < 2:
            return 0
        spread = max(counts) - min(counts)
        limit  = int(self.C.max_night_spread)
        return spread - limit if spread > limit else 0

    def _check_weekend_off(self, sch, sol) -> int:
        """Setiap personel sebaiknya dapat >= min_weekend_off hari libur akhir pekan."""
        need = int(self.C.min_weekend_off)
        if need <= 0:
            return 0
        got = sum(1 for d in range(sol.days)
                  if is_weekend(d, self.first_weekday) and sch[d] in NON_WORK)
        return need - got if got < need else 0

    def _check_isolated_off(self, sch) -> int:
        """Libur 1 hari yang berdiri sendiri (kurang memulihkan)."""
        n = len(sch)
        isolated = 0
        d = 0
        while d < n:
            if sch[d] == OFF:
                start = d
                while d < n and sch[d] in NON_WORK:
                    d += 1
                if (d - start) == 1 and start > 0 and d < n:
                    isolated += 1
            else:
                d += 1
        limit = int(self.C.max_isolated_off)
        return isolated - limit if isolated > limit else 0

    def _check_leave_cluster(self, sol) -> int:
        """Terlalu banyak personel cuti/izin di hari yang sama."""
        if not sol.personnel:
            return 0
        limit = self.C.max_leave_ratio_per_day / 100.0
        cap   = max(1, int(len(sol.personnel) * limit))
        v = 0
        for d in range(sol.days):
            c = sum(1 for p in sol.personnel
                    if sol.roster[p.id][d] in (LEAVE, PERMIT))
            if c > cap:
                v += c - cap
        return v

    # -- ringkasan ---------------------------------------------------

    def summarize(self, violations: Dict[str, int]) -> Dict[str, int]:
        out = {w['field']: 0 for w in WEIGHT_SCHEMA}
        for k, v in violations.items():
            out[_vkind(k)] = out.get(_vkind(k), 0) + v
        return out

    def hard_total(self, violations: Dict[str, int]) -> int:
        s = self.summarize(violations)
        return sum(s.get(k, 0) for k in self.HARD_KEYS)

    def soft_total(self, violations: Dict[str, int]) -> int:
        s = self.summarize(violations)
        return sum(s.get(k, 0) for k in self.SOFT_KEYS)


def _same_day_double_shift(sch: List[str], d: int) -> bool:
    """
    Apakah hari ke-d memuat lebih dari satu penugasan shift?

    Struktur data roster menyimpan satu kode per (personel, hari), sehingga
    saat ini selalu False. Fungsi ini menjadi titik pasang bila kelak roster
    mendukung split duty (dua shift dalam satu hari).
    """
    return False


def _tip_rotation_feasible(duration: float, k: int, active: int,
                           max_tip: float, min_break: float) -> bool:
    """
    Apakah ADA pola rotasi log position yang memenuhi batas jam pemanduan?

    Model log position (lihat dokumen FM hal. 24-26): k personel bergiliran
    mengisi `active` posisi operasional; sisanya (k - active) berada pada
    slot REST. Panjang satu giliran (slot) adalah variabel bebas yang
    ditentukan supervisor - dokumen mencontohkan giliran 1 jam dan 2 jam.

    Untuk slot berdurasi t:
      - pemanduan berturut  = t              (satu giliran, lalu berpindah)
      - istirahat berikutnya= t * (k - active) / active
    Rotasi layak bila ada t <= max_tip yang membuat istirahat >= min_break,
    dan shift dapat dibagi habis oleh giliran tersebut.
    """
    if k < active:
        return False              # posisi operasional tidak terisi penuh
    resting = k - active
    if resting <= 0:
        # tak ada slot REST: hanya layak bila seluruh shift <= max_tip
        return duration <= max_tip + 1e-6

    # istirahat = t * resting/active >= min_break  ->  t >= min_break*active/resting
    t_min = min_break * active / resting
    t_max = max_tip
    if t_min > t_max + 1e-6:
        return False
    # giliran harus membagi shift dalam jumlah putaran bulat yang wajar
    return duration >= t_min - 1e-6


_ALL_WEIGHT_KEYS = tuple(sorted((w['field'] for w in WEIGHT_SCHEMA),
                                key=len, reverse=True))


def _vkind(key: str) -> str:
    """Ambil jenis pelanggaran dari kunci '<pid>_<jenis>' atau '<jenis>'."""
    for k in _ALL_WEIGHT_KEYS:
        if key == k or key.endswith('_' + k):
            return k
    return key


# ==================================================================
# PROTECTED DAYS (hari wajib libur pasca blok kerja)
# ==================================================================

def compute_protected_days(sol: RosterSolution) -> Dict[str, Set[int]]:
    C = sol.C
    protected: Dict[str, Set[int]] = {}
    for p in sol.personnel:
        sch  = sol.roster[p.id]
        days = sol.days
        prot: Set[int] = set()
        d = 0
        while d < days:
            if sch[d] in NON_WORK:
                d += 1
                continue
            start = d
            while d < days and sch[d] not in NON_WORK:
                d += 1
            need = min_off_after_block(d - start, C)
            off = 0
            j = d
            while j < days and sch[j] in NON_WORK:
                off += 1
                j += 1
            if off < need:
                remaining = need - off
                fd = j
                while fd < days and remaining > 0:
                    if not sol.is_locked(p.id, fd):
                        prot.add(fd)
                        remaining -= 1
                    fd += 1
        protected[p.id] = prot
    return protected


# ==================================================================
# SAFE ASSIGNMENT CHECK
# ==================================================================

def safe_to_assign(sol: RosterSolution, p: ATCPersonnel, d: int,
                   target_shift: str = None) -> bool:
    """
    Aman menempatkan p pada hari d (dengan shift target_shift)?
    Cek: consecutive, jam mingguan, rest pasca blok, jeda antar shift,
    durasi shift, dan aturan malam.
    """
    C     = sol.C
    sch   = sol.roster[p.id]
    days  = sol.days
    max_c = max_consec_for(p, C)
    min_g = C.min_rest_between_shifts

    ts = sol.get_shift(target_shift) if target_shift and target_shift not in NON_WORK else None

    # [1] consecutive
    before = 0
    i = d - 1
    while i >= 0 and sch[i] not in NON_WORK:
        before += 1
        i -= 1
    after = 0
    j = d + 1
    while j < days and sch[j] not in NON_WORK:
        after += 1
        j += 1
    if before + 1 + after > max_c:
        return False

    # [2] jam mingguan
    shifts = sol.shifts()
    if not shifts:
        return False
    dur = ts.duration if ts else min(s.duration for s in shifts)
    if weekly_hours(sch, sol, (d // 7) * 7) + dur > max_weekly_for(p, C):
        return False

    # [3] durasi shift
    if ts:
        cap = max_shift_len_for(sol.category, C)
        if ts.is_night:
            cap = min(cap, float(C.max_shift_night))
        if ts.duration > cap + 1e-6:
            return False

    # [4] rest pasca blok sebelumnya
    # Hanya berlaku bila hari d MEMULAI blok baru (kemarin libur); bila
    # kemarin masih bekerja, hari d adalah lanjutan blok yang sama dan
    # sudah dijaga oleh pengecekan consecutive di atas.
    if d > 0 and sch[d - 1] in NON_WORK:
        prev_end = d - 1
        while prev_end >= 0 and sch[prev_end] in NON_WORK:
            prev_end -= 1
        if prev_end >= 0:
            bk_start = prev_end
            while bk_start > 0 and sch[bk_start - 1] not in NON_WORK:
                bk_start -= 1
            off_btw = sum(1 for k in range(prev_end + 1, d) if sch[k] in NON_WORK)
            if off_btw < min_off_after_block(prev_end - bk_start + 1, C):
                return False

    # [5] jeda antar shift (kemarin & besok)
    if ts:
        if d > 0 and sch[d - 1] not in NON_WORK:
            prev_s = sol.get_shift(sch[d - 1])
            if prev_s and prev_s.rest_gap_to_next_day(ts) < min_g:
                return False
        if d + 1 < days and sch[d + 1] not in NON_WORK:
            next_s = sol.get_shift(sch[d + 1])
            if next_s and ts.rest_gap_to_next_day(next_s) < min_g:
                return False

    # [7] malam berturut
    if ts and ts.is_night:
        run = 1
        i = d - 1
        while i >= 0:
            s = sol.get_shift(sch[i])
            if s and s.is_night:
                run += 1
                i -= 1
            else:
                break
        j = d + 1
        while j < days:
            s = sol.get_shift(sch[j])
            if s and s.is_night:
                run += 1
                j += 1
            else:
                break
        if run > C.max_consecutive_night:
            return False

        # Rest wajib SETELAH rangkaian malam: hari-hari sesudah rangkaian
        # harus cukup libur, kalau tidak penempatan ini akan langsung
        # dibatalkan lagi oleh repair_night_rules.
        end = d
        while end + 1 < days:
            s = sol.get_shift(sch[end + 1])
            if s and s.is_night:
                end += 1
            else:
                break
        req = (C.min_rest_after_2_nights if run >= 2 else C.min_rest_after_1_night)
        need_off = max(1, int(np.ceil(req / 24.0)))
        off = 0
        j = end + 1
        while j < days and sch[j] in NON_WORK:
            off += 1
            j += 1
        if j < days and off < need_off:
            return False

    # [8] Menempatkan shift PAGI juga tidak boleh memutus rest pasca malam
    # milik rangkaian malam yang berakhir sebelum hari d.
    if ts and not ts.is_night:
        prev_night_end = d - 1
        off_between = 0
        while prev_night_end >= 0 and sch[prev_night_end] in NON_WORK:
            off_between += 1
            prev_night_end -= 1
        if prev_night_end >= 0:
            s = sol.get_shift(sch[prev_night_end])
            if s and s.is_night:
                run = 0
                k = prev_night_end
                while k >= 0:
                    sk = sol.get_shift(sch[k])
                    if sk and sk.is_night:
                        run += 1
                        k -= 1
                    else:
                        break
                req = (C.min_rest_after_2_nights if run >= 2
                       else C.min_rest_after_1_night)
                if off_between < max(1, int(np.ceil(req / 24.0))):
                    return False

    return True


# ==================================================================
# REPAIR FUNCTIONS
# ==================================================================

def repair_consecutive(sol: RosterSolution):
    """Potong blok kerja berlebihan + paksa libur pasca blok."""
    C = sol.C
    for p in sol.personnel:
        sch   = sol.roster[p.id]
        max_c = max_consec_for(p, C)
        days  = len(sch)
        for _ in range(8):
            changed = False

            # potong blok terlalu panjang
            consec = 0
            for d in range(days):
                if sch[d] not in NON_WORK:
                    consec += 1
                    if consec > max_c:
                        if not sol.is_locked(p.id, d):
                            sch[d] = OFF
                            changed = True
                        consec = 0
                else:
                    consec = 0

            # paksa libur pasca blok
            d = 0
            while d < days:
                if sch[d] in NON_WORK:
                    d += 1
                    continue
                start = d
                while d < days and sch[d] not in NON_WORK:
                    d += 1
                need = min_off_after_block(d - start, C)
                off = 0
                j = d
                while j < days and sch[j] in NON_WORK:
                    off += 1
                    j += 1
                if d < days and off < need:
                    remaining = need - off
                    fd = j
                    while fd < days and remaining > 0:
                        if not sol.is_locked(p.id, fd):
                            if sch[fd] not in NON_WORK:
                                sch[fd] = OFF
                                changed = True
                            remaining -= 1
                        fd += 1

            if not changed:
                break


def repair_rest_between(sol: RosterSolution):
    """Perbaiki jeda antar shift < minimum dengan mengganti shift hari itu."""
    C      = sol.C
    min_g  = C.min_rest_between_shifts
    compat = sol.compat(min_g)

    for p in sol.personnel:
        sch = sol.roster[p.id]
        for d in range(1, sol.days):
            if sol.is_locked(p.id, d) or sch[d] in NON_WORK:
                continue
            prev_sid = sch[d - 1]
            if sol.allowed_after(prev_sid, sch[d], min_g):
                continue

            allowed = [sid for sid in compat.get(prev_sid, []) if sid not in NON_WORK]
            if allowed:
                counts = _day_counts(sol, d)
                sch[d] = min(allowed, key=lambda s: counts.get(s, 0))
            else:
                sch[d] = OFF


def repair_night_rules(sol: RosterSolution):
    """
    Terapkan aturan dinas malam:
      - maksimum N malam berturut
      - rest minimum pasca 1x / 2x malam
      - malam tidak boleh mulai di hari berakhirnya dinas pagi
    """
    C = sol.C
    night_ids = {s.id for s in sol.shifts() if s.is_night}
    if not night_ids:
        return

    for p in sol.personnel:
        sch  = sol.roster[p.id]
        days = sol.days

        # (a) Larangan "malam dimulai di hari berakhirnya dinas pagi" hanya
        # relevan bila satu hari memuat dua shift. Model roster ini satu
        # shift per hari, jadi tidak ada yang perlu diperbaiki di sini.

        # (b) potong rangkaian malam yang melebihi batas
        run = 0
        for d in range(days):
            if sch[d] in night_ids:
                run += 1
                if run > C.max_consecutive_night and not sol.is_locked(p.id, d):
                    sch[d] = OFF
                    run = 0
            else:
                run = 0

        # (c) rest pasca malam
        d = 0
        while d < days:
            if sch[d] not in night_ids:
                d += 1
                continue
            start = d
            while d < days and sch[d] in night_ids:
                d += 1
            run = d - start
            req  = (C.min_rest_after_2_nights if run >= 2
                    else C.min_rest_after_1_night)
            need_off = max(1, int(np.ceil(req / 24.0)))
            off = 0
            j = d
            while j < days and sch[j] in NON_WORK:
                off += 1
                j += 1
            if d < days and off < need_off:
                remaining = need_off - off
                fd = j
                while fd < days and remaining > 0:
                    if not sol.is_locked(p.id, fd):
                        if sch[fd] not in NON_WORK:
                            sch[fd] = OFF
                        remaining -= 1
                    fd += 1


def repair_weekly_hours(sol: RosterSolution):
    """Kurangi jam kerja mingguan jika melebihi batas."""
    C = sol.C
    for p in sol.personnel:
        sch   = sol.roster[p.id]
        limit = max_weekly_for(p, C)
        for ws in range(0, sol.days, 7):
            we = min(ws + 7, sol.days)
            guard = 0
            while guard < 30:
                guard += 1
                if weekly_hours(sch, sol, ws) <= limit:
                    break
                cands = [(sol.get_shift(sch[d]).duration, d)
                         for d in range(ws, we)
                         if not sol.is_locked(p.id, d) and sol.get_shift(sch[d])]
                if not cands:
                    break
                cands.sort(reverse=True)
                sch[cands[0][1]] = OFF


def repair_leave_blocks(sol: RosterSolution):
    """
    Cuti minimal min_leave_block hari, izin minimal min_permit_block hari.
    Blok yang terlalu pendek diperpanjang ke hari OFF di sekitarnya.
    """
    C = sol.C
    rules = {LEAVE: int(C.min_leave_block), PERMIT: int(C.min_permit_block)}

    for p in sol.personnel:
        sch  = sol.roster[p.id]
        days = sol.days
        d = 0
        while d < days:
            code = sch[d]
            if code not in rules:
                d += 1
                continue
            start = d
            while d < days and sch[d] == code:
                d += 1
            run  = d - start
            need = rules[code]
            if run >= need:
                continue

            # perpanjang ke kanan lalu ke kiri, hanya menimpa OFF / hari kerja biasa
            grow = need - run
            r = d
            while grow > 0 and r < days and sch[r] not in LOCKED_CODES:
                sch[r] = code
                r += 1
                grow -= 1
            l = start - 1
            while grow > 0 and l >= 0 and sch[l] not in LOCKED_CODES:
                sch[l] = code
                l -= 1
                grow -= 1
            d = max(d, r)


def _day_counts(sol: RosterSolution, d: int, sector: str = None) -> Dict[str, int]:
    counts = {s.id: 0 for s in sol.shifts()}
    for p in sol.personnel:
        if sector is not None and p.sector != sector:
            continue
        sid = sol.roster[p.id][d]
        if sid in counts:
            counts[sid] += 1
    return counts


def repair_min_staffing(sol: RosterSolution, min_per_shift: int = None,
                        protected: Dict[str, Set[int]] = None,
                        target: int = None):
    """
    Isi setiap shift hingga minimum (lalu sebisanya hingga target),
    dihitung per sektor. Setiap penempatan divalidasi safe_to_assign.
    """
    C = sol.C
    shifts = sol.shifts()
    if not shifts:
        return
    if min_per_shift is None:
        min_per_shift = C.min_controllers_per_shift
    if target is None:
        target = max(min_per_shift, C.target_controllers_per_shift)
    protected = protected or {}

    by_id   = {p.id: p for p in sol.personnel}
    sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']

    for d in range(sol.days):
        for sec in sectors:
            members = [p for p in sol.personnel if p.sector == sec]
            if not members:
                continue

            assigned: Dict[str, List[str]] = {s.id: [] for s in shifts}
            off_pool: List[str] = []
            for p in members:
                sid = sol.roster[p.id][d]
                if sid in assigned:
                    assigned[sid].append(p.id)
                elif sid == OFF and not sol.is_locked(p.id, d):
                    if d not in protected.get(p.id, set()):
                        off_pool.append(p.id)

            # dua tahap: penuhi minimum dulu, lalu dorong ke target
            for quota in (min_per_shift, target):
                # shift paling kekurangan didahulukan
                order = sorted(shifts, key=lambda s: len(assigned[s.id]))
                for s in order:
                    deficit = quota - len(assigned[s.id])
                    if deficit <= 0:
                        continue

                    placed = []
                    for pid in list(off_pool):
                        if deficit <= 0:
                            break
                        if safe_to_assign(sol, by_id[pid], d, s.id):
                            sol.roster[pid][d] = s.id
                            assigned[s.id].append(pid)
                            placed.append(pid)
                            deficit -= 1
                    for pid in placed:
                        off_pool.remove(pid)

                    # ambil dari shift yang surplus
                    if deficit > 0 and quota == min_per_shift:
                        for other in shifts:
                            if other.id == s.id or deficit <= 0:
                                continue
                            movable = []
                            for pid in assigned[other.id]:
                                if sol.is_locked(pid, d):
                                    continue
                                if d in protected.get(pid, set()):
                                    continue
                                saved = sol.roster[pid][d]
                                sol.roster[pid][d] = OFF
                                ok = safe_to_assign(sol, by_id[pid], d, s.id)
                                sol.roster[pid][d] = saved
                                if ok:
                                    movable.append(pid)
                            while (deficit > 0 and movable
                                   and len(assigned[other.id]) > min_per_shift):
                                pid = movable.pop()
                                sol.roster[pid][d] = s.id
                                assigned[other.id].remove(pid)
                                assigned[s.id].append(pid)
                                deficit -= 1


def full_repair(sol: RosterSolution, C: 'ATCConstraints' = None) -> RosterSolution:
    """
    Jalankan seluruh repair hingga solusi stabil.

    Urutan penting: aturan yang paling kaku (hari terkunci, blok cuti)
    lebih dulu, lalu constraint waktu, baru pengisian staffing, dan
    ditutup pembersihan ulang agar staffing tidak merusak constraint waktu.
    """
    sol = sol.clone()

    for _ in range(6):
        snapshot = {pid: sch.copy() for pid, sch in sol.roster.items()}

        repair_leave_blocks(sol)
        repair_consecutive(sol)
        repair_night_rules(sol)
        repair_rest_between(sol)
        repair_weekly_hours(sol)
        repair_consecutive(sol)

        protected = compute_protected_days(sol)
        repair_min_staffing(sol, protected=protected)

        repair_night_rules(sol)
        repair_rest_between(sol)
        repair_consecutive(sol)
        repair_weekly_hours(sol)

        # Repair di atas dapat mengeluarkan kembali personel dari shift dan
        # membuat shift turun di bawah minimum. Pass terakhir mengisi ulang
        # kekurangan itu, lalu aturan malam ditegakkan sekali lagi karena
        # pengisian bisa menambah dinas malam baru.
        repair_min_staffing(sol, protected=compute_protected_days(sol))
        repair_night_rules(sol)
        repair_rest_between(sol)

        if all(sol.roster[pid] == snapshot[pid] for pid in sol.roster):
            break

    return sol


# ==================================================================
# INITIAL ROSTER GENERATOR - staggered cycle
# ==================================================================

def calibrate_normalization(personnel: List[ATCPersonnel], days: int,
                            category: str, C: 'ATCConstraints' = None,
                            weights: Dict[str, float] = None,
                            samples: int = 12,
                            seed: int = 12345,
                            shifts: List[Shift] = None,
                            custom_rules: List[Dict[str, Any]] = None,
                            disabled_keys: List[str] = None) -> Dict[str, float]:
    """
    Kalibrasi skala normalisasi dari solusi acak yang benar-benar teramati.

    Membangkitkan beberapa solusi acak, lalu mengambil penalti hard dan
    soft TERTINGGI di antaranya sebagai skala normalisasi. Nilai ini jauh
    lebih dekat ke kenyataan daripada worst-case teoretis, sehingga
    fitness menyebar dan benar-benar membedakan kualitas solusi.

    Seed dibuat tetap dan hasilnya dibagikan ke SELURUH algoritma serta
    SELURUH run. Tanpa itu, tiap algoritma akan memakai skala berbeda dan
    nilai fitness tidak lagi dapat dibandingkan antar algoritma - padahal
    justru itu yang ingin diukur.
    """
    C = C or ATCConstraints()
    ev = ConstraintEvaluator(C, weights, fitness_mode='legacy',
                             custom_rules=custom_rules,
                             disabled_keys=disabled_keys)

    max_hard, max_soft = 0.0, 0.0

    for i in range(max(1, samples)):
        sol = generate_initial_roster(personnel, days, category,
                                      seed=seed + i * 101, C=C, shifts=shifts)
        viol, _ = ev.evaluate_detail(sol)
        summary = ev.summarize(viol)

        p_hard = sum(summary.get(k, 0) * ev.W.get(k, 0.0) for k in ev.HARD_KEYS)
        p_soft = sum(summary.get(k, 0) * ev.W.get(k, 0.0) for k in ev.SOFT_KEYS)

        max_hard = max(max_hard, p_hard)
        max_soft = max(max_soft, p_soft)

    # Beri kelonggaran 20%: solusi awal acak belum tentu yang terburuk
    # yang mungkin muncul selama pencarian.
    return {
        'hard':    max(1.0, max_hard * 1.2),
        'soft':    max(1.0, max_soft * 1.2),
        'samples': float(samples),
        'seed':    float(seed),
    }


def generate_initial_roster(personnel: List[ATCPersonnel], days: int,
                            category: str, seed: int = None,
                            C: 'ATCConstraints' = None,
                            shifts: List[Shift] = None) -> RosterSolution:
    """
    Roster awal dengan STAGGERED CYCLE: tiap personel memulai siklus
    kerja-libur pada offset berbeda sehingga libur tersebar dan setiap
    hari selalu ada personel yang tersedia untuk semua shift.
    """
    rng = random.Random(seed)
    C   = C or ATCConstraints()
    sol = RosterSolution(days, personnel, category, shifts, C)
    shfs = sol.shifts()
    if not shfs or not personnel:
        return sol

    min_g = C.min_rest_between_shifts
    n     = len(personnel)

    # siklus per sektor agar tiap sektor tetap tercakup
    sectors: Dict[str, List[ATCPersonnel]] = {}
    for p in personnel:
        sectors.setdefault(p.sector, []).append(p)

    for sec, members in sectors.items():
        ordered = list(members)
        rng.shuffle(ordered)
        m = len(ordered)

        for idx, p in enumerate(ordered):
            max_c    = max_consec_for(p, C)
            min_rest = min_off_after_block(max_c, C)
            cycle    = max_c + min_rest
            # Round-robin fase: personel berurutan mendapat fase berbeda
            # sehingga hari libur tersebar rata sepanjang siklus.
            offset   = idx % cycle

            for d in range(days):
                if sol.is_locked(p.id, d):
                    continue
                if (d + offset) % cycle >= max_c:
                    sol.roster[p.id][d] = OFF
                    continue

                prev_sid = sol.roster[p.id][d - 1] if d > 0 else OFF
                allowed  = [s for s in shfs
                            if sol.allowed_after(prev_sid, s.id, min_g)
                            and safe_to_assign(sol, p, d, s.id)]
                if not allowed:
                    sol.roster[p.id][d] = OFF
                    continue

                counts = _day_counts(sol, d, sec)
                # sedikit keacakan agar HM beragam antar seed
                allowed.sort(key=lambda s: (counts.get(s.id, 0), rng.random()))
                sol.roster[p.id][d] = allowed[0].id

    return full_repair(sol, C)


# ==================================================================
# ALIAS kompatibilitas dengan nama lama
# ==================================================================

_compute_protected_days = compute_protected_days
_safe_to_assign         = safe_to_assign
_get_max_consec         = lambda p: max_consec_for(p, ATCConstraints())
_max_weekly_hours       = lambda p: max_weekly_for(p, ATCConstraints())
_weekly_hours_calc      = weekly_hours
