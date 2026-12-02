"""
Alat bersama untuk skrip pengujian di folder ini.

Pengujian memakai JALUR YANG SAMA dengan aplikasi web: pola kerja diambil
lewat app._run_config, personel dibangun lewat app._build_personnel, dan
optimizer dibuat lewat app._build_optimizer dengan fitness mode 'gated'
serta kalibrasi yang sama seperti job /api/optimize. Bedanya hanya:
  - seed diatur per run supaya hasil bisa diulang,
  - jumlah iterasi (NI) dan populasi bisa diatur dari baris perintah,
  - dataset personel dibangkitkan dengan seed tetap (make_personnel).

Semua file data aplikasi (pola, aturan, pengguna, arsip roster) diarahkan
ke folder sementara, jadi menjalankan pengujian tidak mengubah data asli.
"""

import contextlib
import io
import math
import os
import random
import statistics
import sys
import tempfile
import time
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix='uji_ailo_')
for _k, _f in [('ROSTER_DIR', 'rosters'), ('RULES_FILE', 'rules.json'),
               ('BUILTIN_RULES_FILE', 'builtin.json'), ('PATTERNS_FILE', 'patterns.json'),
               ('USERS_FILE', 'users.json')]:
    os.environ[_k] = os.path.join(_TMP, _f)
# Pengujian tidak boleh menyentuh database produksi.
os.environ.pop('DATABASE_URL', None)
os.environ.setdefault('FLASK_SECRET_KEY', 'uji-lokal')
# Akun admin sementara, hanya hidup di folder sementara di atas.
os.environ['ADMIN_USERNAME'] = 'uji_admin'
os.environ['ADMIN_PASSWORD'] = 'UjiLokal-12345'
TEST_ADMIN = ('uji_admin', 'UjiLokal-12345')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A                                   # noqa: E402
from core.constraints import NON_WORK, OFF, LEAVE, PERMIT, TRAINING, SICK  # noqa: E402

ALGO_LABEL = {'kma': 'KMA', 'hsa': 'HSA', 'ga': 'GA', 'nsga2': 'NSGA-II', 'vns': 'VNS'}
OUT_DIR = os.path.join(HERE, 'hasil')
os.makedirs(OUT_DIR, exist_ok=True)


# ------------------------------------------------------------------
# Dataset
# ------------------------------------------------------------------
def make_personnel(n: int, days: int, seed: int = 42) -> List[Dict[str, Any]]:
    """
    Personel sintetis dengan ketidakhadiran yang sudah ditetapkan.

    Sekitar 1 dari 6 orang cuti 3 hari berurutan, 1 dari 8 izin 1 hari,
    1 dari 10 diklat 2 hari, dan 1 dari 12 sakit 1 hari. Tanggal 1-based,
    sama seperti data yang dikirim halaman web.
    """
    rng = random.Random(seed)
    out = []
    for i in range(n):
        p = {'id': 'P%03d' % (i + 1), 'name': 'Personel %d' % (i + 1), 'sector': 'UMUM',
             'leave_days': [], 'permit_days': [], 'training_days': [], 'sick_days': []}
        if i % 6 == 0:
            s = rng.randint(1, max(1, days - 3))
            p['leave_days'] = [s, s + 1, s + 2]
        if i % 8 == 3:
            p['permit_days'] = [rng.randint(1, days)]
        if i % 10 == 5:
            s = rng.randint(1, max(1, days - 1))
            p['training_days'] = [s, s + 1]
        if i % 12 == 7:
            p['sick_days'] = [rng.randint(1, days)]
        # hindari tanggal yang bertabrakan antar jenis ketidakhadiran
        taken = set()
        for k in ('leave_days', 'permit_days', 'training_days', 'sick_days'):
            p[k] = [d for d in p[k] if 1 <= d <= days and d not in taken]
            taken.update(p[k])
        out.append(p)
    return out


# ------------------------------------------------------------------
# Metrik pemerataan
# ------------------------------------------------------------------
def gini(values: List[float]) -> float:
    v = sorted(float(x) for x in values)
    n = len(v)
    s = sum(v)
    if n == 0 or s == 0:
        return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(v))
    return (2 * cum) / (n * s) - (n + 1) / n


def spread(values: List[float]) -> Dict[str, float]:
    if not values:
        return {'mean': 0, 'std': 0, 'min': 0, 'max': 0, 'gini': 0}
    return {'mean': statistics.mean(values), 'std': statistics.pstdev(values),
            'min': min(values), 'max': max(values), 'gini': gini(values)}


# ------------------------------------------------------------------
# Validasi silang independen
# ------------------------------------------------------------------
def cross_check(sol, personnel_dicts, C) -> Dict[str, int]:
    """
    Periksa ulang tiga aturan wajib dengan kode yang terpisah dari evaluator
    aplikasi, untuk memastikan angka 'hard violation = 0' memang benar:
      1. ketidakhadiran yang diinput tidak tertimpa shift,
      2. jumlah personel tiap shift tiap hari >= minimum,
      3. jeda antara shift hari ini dan besok >= jeda minimal.
    """
    shifts = {s.id: s for s in sol.shifts()}
    code_of = {'leave_days': LEAVE, 'permit_days': PERMIT,
               'training_days': TRAINING, 'sick_days': SICK}
    absence_err = 0
    for p in personnel_dicts:
        row = sol.roster[p['id']]
        for k, code in code_of.items():
            for d in p[k]:
                if row[d - 1] != code:
                    absence_err += 1

    staffing_err = 0
    teams = sorted({p.sector for p in sol.personnel})
    for d in range(sol.days):
        for t in teams:
            for sid in shifts:
                cnt = sum(1 for p in sol.personnel
                          if p.sector == t and sol.roster[p.id][d] == sid)
                if cnt < C.min_controllers_per_shift:
                    staffing_err += 1

    rest_err = 0
    for p in sol.personnel:
        row = sol.roster[p.id]
        for d in range(sol.days - 1):
            a, b = shifts.get(row[d]), shifts.get(row[d + 1])
            if a and b:
                dur = (a.end_hour - a.start_hour) % 24 or 24
                gap = (24 + b.start_hour) - (a.start_hour + dur)
                if gap < C.min_rest_between_shifts - 1e-9:
                    rest_err += 1
    return {'cek_cuti_izin': absence_err, 'cek_min_personel': staffing_err,
            'cek_jeda_shift': rest_err}


# ------------------------------------------------------------------
# Satu run
# ------------------------------------------------------------------
def run_one(algo: str, pattern_id: str, n: int, days: int, seed: int,
            ni: int = 100, pop: int = 20, month: str = '2026-04',
            custom_rules=None, data_seed: int = 42) -> Dict[str, Any]:
    pattern, category, C, weights, shifts = A._run_config({'pattern': pattern_id}, False)
    pdicts = make_personnel(n, days, seed=data_seed)
    personnel = A._build_personnel(pdicts, category, days)
    err = A._staffing_error(personnel, shifts, C, pattern)
    if err:
        return {'error': err}

    params = {'ni': ni, 'hms': pop, 'pop_size': pop}

    def _f(key, default, cast=float):
        try:
            return cast(params.get(key, default))
        except (TypeError, ValueError):
            return default

    random.seed(seed)
    t0 = time.time()
    with contextlib.redirect_stdout(io.StringIO()):
        calib = A._calibrate(personnel, days, category, C, weights, shifts, custom_rules)
        opt = A._build_optimizer(algo, C, weights, shifts, A._first_weekday(month), _f, days,
                                 calibration=calib, fitness_mode='gated',
                                 custom_rules=custom_rules)
        opt.seed = seed
        sol, conv = opt.optimize(personnel=personnel, days=days, category=category)
        st = opt.get_statistics(sol)
    elapsed = time.time() - t0

    summ = st['violation_summary']
    W = opt.eval.W
    soft_penalty = sum(summ.get(k, 0) * W.get(k, 0.0) for k in opt.eval.SOFT_KEYS)
    hours = [p['total_hours'] for p in st['personnel_stats']]
    nights = [p['night_shifts'] for p in st['personnel_stats']]
    # pemerataan hanya untuk personel yang bisa bekerja penuh (tanpa cuti panjang)
    full = [p for p in st['personnel_stats']
            if p['leave_days'] + p['permit_days'] + p['training_days'] + p['sick_days'] == 0]
    hours_full = [p['total_hours'] for p in full] or hours
    nights_full = [p['night_shifts'] for p in full] or nights

    rec = {
        'algoritma': ALGO_LABEL.get(algo, algo), 'pola': pattern['name'], 'pola_id': pattern_id,
        'personel': n, 'hari': days, 'seed': seed, 'ni': ni, 'populasi': pop,
        'fitness': round(st['fitness'], 6),
        'hard': st['hard_violations'], 'soft': st['soft_violations'],
        'penalti_soft': round(soft_penalty, 3),
        'valid': int(st['hard_violations'] == 0),
        'konvergen_iter': getattr(opt, 'converged_at', 0) or len(conv),
        'waktu_detik': round(elapsed, 2),
        'jam_rata': round(statistics.mean(hours), 2),
        'jam_std': round(spread(hours_full)['std'], 3),
        'jam_gini': round(spread(hours_full)['gini'], 4),
        'jam_selisih': round(max(hours_full) - min(hours_full), 1),
        'malam_std': round(spread(nights_full)['std'], 3),
        'malam_gini': round(spread(nights_full)['gini'], 4),
        'malam_selisih': max(nights_full) - min(nights_full) if nights_full else 0,
        'kurva': [round(c, 6) for c in conv],
    }
    for k in opt.eval.HARD_KEYS:
        rec['H_' + k] = summ.get(k, 0)
    for k in opt.eval.SOFT_KEYS:
        rec['S_' + k] = summ.get(k, 0)
    rec.update(cross_check(sol, pdicts, C))
    return rec


def write_csv(path: str, rows: List[Dict[str, Any]], skip=('kurva',)):
    import csv
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys and k not in skip:
                keys.append(k)
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def parallel(tasks, worker, procs=None):
    """Jalankan worker(task) secara paralel; urutan hasil sama dengan tasks."""
    import multiprocessing as mp
    procs = procs or max(1, (os.cpu_count() or 2))
    if procs == 1:
        return [worker(t) for t in tasks]
    with mp.get_context('fork' if hasattr(os, 'fork') else 'spawn').Pool(procs) as pool:
        return pool.map(worker, tasks, chunksize=1)
