"""
Benchmark komparatif algoritma penjadwalan shift kerja.

Dataset sintetis di sini SENGAJA tetap (profil 24 jam 5 shift, dua tim
berlabel TWR/APP dari studi kasus awal) agar hasil penelitian lama dapat
direproduksi. Dataset ini terpisah dari pola kerja di aplikasi web.

Menjalankan HSA, GA, NSGA-II, KMA, dan VNS pada DATASET YANG SAMA
sebanyak N kali run, lalu menghasilkan seluruh tabel yang dibutuhkan
proposal Bab 3.7.4:

    Tabel 3.2  - fitness tiap run per algoritma
    Tabel 3.3  - rekapitulasi metrik (fitness, konvergensi, HC/SC violation)
    Tabel 3.4  - uji Wilcoxon Signed-Rank antar pasangan algoritma

Keadilan perbandingan dijaga dengan tiga cara:
  1. Dataset identik untuk seluruh algoritma
  2. Seed identik per run (run ke-i memakai seed yang sama di semua algoritma)
  3. Fungsi evaluasi dan kunci perbandingan identik (lihat core/base.py)

PEMAKAIAN
---------
    python bench.py                                   # 5 algoritma, 10 run
    python bench.py --runs 30 --ni 400
    python bench.py --algos hsa,ga,nsga2,kma,vns --runs 20
    python bench.py --personnel 60 --days 30 --out hasil/
"""

import os
import sys
import csv
import json
import time
import random
import argparse
import statistics
from typing import List, Dict, Tuple

import core.constraints as K
from core.constraints import Personnel, calibrate_normalization
from core.harmony_search import HarmonySearchOptimizer
from core.hsa_pure import PureHarmonySearchOptimizer
from core.nsga2 import NSGA2Optimizer
from core.ga import GeneticAlgorithmOptimizer
from core.vns import VNSOptimizer
from core.komodo import KomodoMlipirOptimizer

try:
    from scipy.stats import wilcoxon
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False


# ==================================================================
# REGISTRY ALGORITMA
# ==================================================================

# 'hsa' adalah HSA MURNI (Geem et al. 2001) - baseline pembanding.
# 'hsa_plus' adalah HSA yang diperkuat tujuh mekanisme tambahan, disediakan
# terpisah untuk analisis ablation dan sebagai rujukan sistem produksi.
ALGORITHMS = {
    'hsa':      ('HSA',      'Harmony Search Algorithm (murni)',     PureHarmonySearchOptimizer),
    'ga':       ('GA',       'Genetic Algorithm (klasik)',           GeneticAlgorithmOptimizer),
    'nsga2':    ('NSGA-II',  'Non-dominated Sorting GA II',          NSGA2Optimizer),
    'kma':      ('KMA',      'Komodo Mlipir Algorithm',              KomodoMlipirOptimizer),
    'vns':      ('VNS',      'Variable Neighborhood Search',         VNSOptimizer),
    'hsa_plus': ('HSA-plus', 'Harmony Search diperkuat (ablation)',  HarmonySearchOptimizer),
}

# HSA-plus sengaja TIDAK masuk perbandingan utama; ia disediakan untuk
# analisis ablation.
DEFAULT_ORDER = ['hsa', 'ga', 'nsga2', 'kma', 'vns']

# Skala normalisasi bersama, diisi sekali di main() lalu dipakai oleh
# seluruh algoritma. Tanpa ini tiap algoritma akan memakai skala berbeda
# dan nilai fitness tidak lagi sebanding.
CALIBRATION = None


def build_optimizer(key: str, args, C, seed: int):
    """
    Bangun optimizer dengan anggaran komputasi yang setara.

    HSA memakai HMS, sedangkan NSGA-II dan KMA memakai
    ukuran populasi. Keduanya diberi nilai yang sama (args.pop) dan
    jumlah iterasi yang sama (args.ni) agar anggaran evaluasi sebanding.
    """
    # Mode fitness dan skala kalibrasi IDENTIK untuk seluruh algoritma,
    # sehingga nilai fitness tetap dapat dibandingkan antar algoritma.
    common = dict(constraints=C, ni=args.ni, first_weekday=args.first_weekday,
                  fitness_mode=args.fitness, calibration=CALIBRATION)

    if key == 'hsa':
        # HSA murni: hanya HMS, HMCR, PAR, BW. Tanpa parameter penguatan.
        return PureHarmonySearchOptimizer(
            hms=args.pop, hmcr=args.hmcr, par=args.par, bw=args.bw,
            seed=seed, **common)

    if key == 'hsa_plus':
        # Varian ablation ini tidak mewarisi BaseOptimizer, sehingga
        # parameter fitness diteruskan langsung ke evaluatornya.
        opt = HarmonySearchOptimizer(
            hms=args.pop, local_search_every=args.local_search,
            constraints=C, ni=args.ni, first_weekday=args.first_weekday)
        opt.eval.fitness_mode = args.fitness
        opt.eval.calibration = dict(CALIBRATION or {})
        return opt

    if key == 'ga':
        # Operator genetik GA identik dengan NSGA-II; yang berbeda hanya
        # mekanisme seleksinya. Parameter Pc/Pm karenanya dibuat sama.
        return GeneticAlgorithmOptimizer(
            pop_size=args.pop, crossover_rate=args.pc,
            mutation_rate=args.pm, seed=seed, **common)

    if key == 'nsga2':
        opt = NSGA2Optimizer(
            pop_size=args.pop, crossover_rate=args.pc,
            mutation_rate=args.pm, seed=seed, **common)
        return opt

    if key == 'vns':
        # Satu-satunya pembanding berbasis trajektori (single-solution).
        return VNSOptimizer(
            k_max=args.vns_kmax, local_rounds=args.vns_rounds,
            seed=seed, **common)

    if key == 'kma':
        opt = KomodoMlipirOptimizer(
            pop_size=args.pop, mlipir_rate=args.mlipir_rate, seed=seed, **common)
        return opt

    raise ValueError('Algoritma tidak dikenal: %s' % key)


# ==================================================================
# DATASET
# ==================================================================

def make_dataset(n_personnel: int, days: int, seed: int = 42
                 ) -> Tuple[List[Personnel], int]:
    """
    Dataset personel sintetis penelitian, dua tim dengan beban operasional
    24 jam (proposal Bab 3.7.1).

    Dibangkitkan dengan seed tetap sehingga SELURUH algoritma dan SELURUH
    run memakai dataset yang persis sama.
    """
    rng = random.Random(seed)
    pers = []
    half = n_personnel // 2

    for i in range(n_personnel):
        sec = 'TWR' if i < half else 'APP'
        leave, permit, training = [], [], []

        if i % 9 == 0:                       # cuti minimal 2 hari
            start = rng.randint(0, max(0, days - 4))
            leave = [start, start + 1, start + 2]
        if i % 11 == 0:                      # izin 1 hari
            permit = [rng.randint(0, days - 1)]
        if i % 13 == 0:                      # diklat
            training = [rng.randint(0, days - 1)]

        pers.append(Personnel(
            id='%s%02d' % (sec, i), name='Personel %d' % (i + 1),
            category='high', sector=sec,
            leave_days=[d for d in leave if d < days],
            permit_days=[d for d in permit if d < days],
            training_days=[d for d in training if d < days],
        ))

    return pers, days


# ==================================================================
# SATU RUN
# ==================================================================

def run_once(key: str, args, C, personnel, days, seed: int,
             quiet: bool = True) -> Dict:
    """Jalankan satu algoritma satu kali, kembalikan metrik lengkapnya."""
    import io, contextlib

    random.seed(seed)
    opt = build_optimizer(key, args, C, seed)

    t0 = time.time()
    if quiet:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sol, conv = opt.optimize(personnel, days, args.category)
    else:
        sol, conv = opt.optimize(personnel, days, args.category)
    elapsed = time.time() - t0

    sc, fit, viol = opt.score(sol)
    summary = opt.eval.summarize(viol)

    hard = sc[0]
    soft = sc[1]
    soft_penalty = sum(summary.get(k, 0) * opt.eval.W.get(k, 0.0)
                       for k in opt.eval.SOFT_KEYS)

    # Iterasi konvergensi: kapan fitness terbaik terakhir kali membaik.
    converged_at = getattr(opt, 'converged_at', 0) or len(conv)

    rec = {
        'algorithm':    ALGORITHMS[key][0],
        'key':          key,
        'seed':         seed,
        'fitness':      round(fit, 6),
        'hard':         hard,
        'soft':         soft,
        'soft_penalty': round(soft_penalty, 4),
        'converged_at': converged_at,
        'iterations':   len(conv),
        'elapsed':      round(elapsed, 2),
        'convergence':  [round(c, 6) for c in conv],
        'hard_detail':  {k: summary.get(k, 0) for k in opt.eval.HARD_KEYS
                         if summary.get(k, 0)},
        'soft_detail':  {k: summary.get(k, 0) for k in opt.eval.SOFT_KEYS
                         if summary.get(k, 0)},
    }

    # metrik khusus per algoritma
    if key == 'vns':
        rec['vns'] = opt.vns_stats()
    if key == 'nsga2':
        rec['pareto_size'] = len(opt.pareto_front)
        rec['pareto_front'] = opt.pareto_front

    return rec


# ==================================================================
# TABEL 3.2 - FITNESS PER RUN
# ==================================================================

def table_fitness_per_run(results: Dict[str, List[Dict]], algos: List[str],
                          baseline: str) -> List[List]:
    """
    Tabel 3.2: fitness tiap run, plus selisih terhadap algoritma baseline.

    Kategori mengikuti proposal: apakah algoritma pembanding lebih baik,
    lebih buruk, atau sama dengan baseline pada run tersebut.
    """
    base_name = ALGORITHMS[baseline][0]
    header = ['Run'] + [ALGORITHMS[a][0] for a in algos]

    others = [a for a in algos if a != baseline]
    for a in others:
        header.append('Selisih (%s-%s)' % (ALGORITHMS[a][0], base_name))
        header.append('Kategori (%s)' % ALGORITHMS[a][0])

    rows = [header]
    n_runs = len(results[algos[0]])

    for i in range(n_runs):
        row = [i + 1]
        for a in algos:
            row.append(round(results[a][i]['fitness'], 4))

        base_fit = results[baseline][i]['fitness']
        for a in others:
            diff = results[a][i]['fitness'] - base_fit
            row.append(round(diff, 4))
            if abs(diff) < 1e-9:
                row.append('Sama')
            elif diff > 0:
                row.append('Lebih baik')
            else:
                row.append('Lebih buruk')
        rows.append(row)

    return rows


# ==================================================================
# TABEL 3.3 - REKAPITULASI METRIK
# ==================================================================

def table_metrics(results: Dict[str, List[Dict]], algos: List[str]) -> List[List]:
    """Tabel 3.3: rekapitulasi seluruh metrik per algoritma."""
    def agg(key_algo, field, fn=statistics.mean):
        vals = [r[field] for r in results[key_algo]]
        return fn(vals)

    metrics = [
        ('Nilai fitness rata-rata',   lambda a: round(agg(a, 'fitness'), 4)),
        ('Nilai fitness terbaik',     lambda a: round(max(r['fitness'] for r in results[a]), 4)),
        ('Nilai fitness terburuk',    lambda a: round(min(r['fitness'] for r in results[a]), 4)),
        ('Standar deviasi fitness',   lambda a: round(
            statistics.pstdev([r['fitness'] for r in results[a]]), 6)),
        ('Iterasi konvergensi rata-rata', lambda a: round(agg(a, 'converged_at'), 1)),
        ('HC violation rata-rata',    lambda a: round(agg(a, 'hard'), 2)),
        ('HC violation terbaik',      lambda a: min(r['hard'] for r in results[a])),
        ('Run dengan HC = 0',         lambda a: sum(1 for r in results[a] if r['hard'] == 0)),
        ('SC violation rata-rata',    lambda a: round(agg(a, 'soft'), 2)),
        ('Total penalti rata-rata',   lambda a: round(agg(a, 'soft_penalty'), 2)),
        ('Waktu rata-rata (detik)',   lambda a: round(agg(a, 'elapsed'), 1)),
    ]

    header = ['Metrik'] + [ALGORITHMS[a][0] for a in algos]
    rows = [header]
    for label, fn in metrics:
        rows.append([label] + [fn(a) for a in algos])
    return rows


# ==================================================================
# TABEL 3.4 - WILCOXON SIGNED-RANK TEST
# ==================================================================

def wilcoxon_manual(x: List[float], y: List[float]) -> Dict:
    """
    Wilcoxon signed-rank dihitung manual sesuai Langkah 1-7 proposal
    Bab 2.5. Dipakai sebagai cadangan bila scipy tidak tersedia, sekaligus
    memperlihatkan komponen W+, W-, dan Z yang diminta Tabel 3.4.
    """
    # Langkah 1: selisih tiap pasangan
    diffs = [b - a for a, b in zip(x, y)]

    # Langkah 2: buang ties (D = 0)
    ties = sum(1 for d in diffs if d == 0)
    nz = [d for d in diffs if d != 0]
    n = len(nz)

    if n == 0:
        return {'n': 0, 'ties': ties, 'w_plus': 0.0, 'w_minus': 0.0,
                'W': 0.0, 'z': 0.0, 'p': 1.0,
                'n_positive': 0, 'n_negative': 0}

    # Langkah 3: ranking |D|, dengan rata-rata untuk nilai kembar
    order = sorted(range(n), key=lambda i: abs(nz[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(nz[order[j + 1]]) == abs(nz[order[i]]):
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1

    # Langkah 4: akumulasi peringkat berdasarkan tanda
    w_plus  = sum(ranks[i] for i in range(n) if nz[i] > 0)
    w_minus = sum(ranks[i] for i in range(n) if nz[i] < 0)

    # Langkah 5: statistik uji
    W = min(w_plus, w_minus)

    # Langkah 6: transformasi ke Z
    mu    = n * (n + 1) / 4.0
    sigma = (n * (n + 1) * (2 * n + 1) / 24.0) ** 0.5
    z = (W - mu) / sigma if sigma > 0 else 0.0

    # p dua sisi lewat aproksimasi normal
    import math
    p = 2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2))))
    p = min(1.0, max(0.0, p))

    return {
        'n': n, 'ties': ties,
        'w_plus': round(w_plus, 2), 'w_minus': round(w_minus, 2),
        'W': round(W, 2), 'z': round(z, 4), 'p': round(p, 6),
        'n_positive': sum(1 for d in nz if d > 0),
        'n_negative': sum(1 for d in nz if d < 0),
    }


def table_wilcoxon(results: Dict[str, List[Dict]], algos: List[str],
                   baseline: str, alpha: float = 0.05) -> List[List]:
    """
    Tabel 3.4: uji Wilcoxon Signed-Rank baseline vs tiap algoritma lain.

    Dihitung atas nilai FITNESS berpasangan per run. Karena run ke-i pada
    seluruh algoritma memakai dataset dan seed yang sama, pasangan data
    memenuhi syarat uji berpasangan.
    """
    base_name = ALGORITHMS[baseline][0]
    base_fit  = [r['fitness'] for r in results[baseline]]

    header = ['Komponen Uji Statistik'] + [
        '%s vs %s' % (base_name, ALGORITHMS[a][0])
        for a in algos if a != baseline]
    rows = {label: [label] for label in [
        'Jumlah Sampel (N)',
        'Negative Ranks',
        'Positive Ranks',
        'Ties',
        'W+ (jumlah rank positif)',
        'W- (jumlah rank negatif)',
        'Statistik W',
        'Z-Score',
        'Asymp. Sig. (2-tailed) / p-value',
        'Kesimpulan Akhir',
    ]}

    for a in algos:
        if a == baseline:
            continue
        other_fit = [r['fitness'] for r in results[a]]
        res = wilcoxon_manual(base_fit, other_fit)

        # verifikasi silang dengan scipy bila tersedia
        p_val = res['p']
        if SCIPY_AVAILABLE and res['n'] > 0:
            try:
                _, p_scipy = wilcoxon(base_fit, other_fit)
                p_val = round(float(p_scipy), 6)
            except ValueError:
                pass    # scipy menolak bila semua selisih nol

        rows['Jumlah Sampel (N)'].append(res['n'])
        rows['Negative Ranks'].append(res['n_negative'])
        rows['Positive Ranks'].append(res['n_positive'])
        rows['Ties'].append(res['ties'])
        rows['W+ (jumlah rank positif)'].append(res['w_plus'])
        rows['W- (jumlah rank negatif)'].append(res['w_minus'])
        rows['Statistik W'].append(res['W'])
        rows['Z-Score'].append(res['z'])
        rows['Asymp. Sig. (2-tailed) / p-value'].append(p_val)
        rows['Kesimpulan Akhir'].append(
            'Signifikan (H0 ditolak)' if p_val < alpha else 'Tidak Signifikan')

    return [header] + list(rows.values())


# ==================================================================
# OUTPUT
# ==================================================================

def print_table(title: str, rows: List[List], widths: List[int] = None):
    """Cetak tabel rapi ke terminal."""
    if not rows:
        return
    n_col = len(rows[0])
    if widths is None:
        widths = []
        for c in range(n_col):
            widths.append(max(len(str(r[c])) if c < len(r) else 0 for r in rows))

    total = sum(widths) + 3 * (n_col - 1)
    print("\n%s" % ('=' * min(total, 120)))
    print("  %s" % title)
    print('=' * min(total, 120))

    for i, row in enumerate(rows):
        cells = []
        for c in range(n_col):
            val = str(row[c]) if c < len(row) else ''
            cells.append(val.ljust(widths[c]) if c == 0 else val.rjust(widths[c]))
        print('  '.join(cells))
        if i == 0:
            print('-' * min(total, 120))
    print()


def write_csv(path: str, rows: List[List]):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(rows)


def save_all(out_dir: str, results: Dict[str, List[Dict]],
             algos: List[str], baseline: str, alpha: float,
             args, total_time: float, completed_runs: int,
             quiet: bool = True) -> Dict:
    """
    Tulis seluruh berkas keluaran dari hasil yang tersedia SAAT INI.

    Dipanggil setiap satu run selesai, sehingga hasil parsial selalu ada
    di disk. Bila proses terhenti di tengah, berkas yang sudah tertulis
    tetap dapat dipakai - cukup catat bahwa jumlah run-nya kurang dari
    rencana (tercatat pada 'completed_runs' di hasil_lengkap.json).

    Mengembalikan ketiga tabel agar pemanggil dapat mencetaknya tanpa
    perlu menghitung ulang.
    """
    t32 = table_fitness_per_run(results, algos, baseline)
    t33 = table_metrics(results, algos)
    t34 = table_wilcoxon(results, algos, baseline, alpha)

    write_csv(os.path.join(out_dir, 'tabel_3_2_fitness_per_run.csv'), t32)
    write_csv(os.path.join(out_dir, 'tabel_3_3_metrik.csv'), t33)
    write_csv(os.path.join(out_dir, 'tabel_3_4_wilcoxon.csv'), t34)
    write_convergence_csv(os.path.join(out_dir, 'convergence_curve.csv'),
                          results, algos)

    payload = {
            'config': vars(args),
            'completed_runs': completed_runs,
            'planned_runs': args.runs,
            'complete': completed_runs >= args.runs,
            'calibration': CALIBRATION,
            'total_time': round(total_time, 1),
            'results': results,
        }
    # Tulis ke file sementara lalu ganti secara atomik agar Ctrl+C/power loss
    # tidak meninggalkan JSON yang terpotong dan tidak dapat di-resume.
    json_path = os.path.join(out_dir, 'hasil_lengkap.json')
    temp_path = json_path + '.tmp'
    with open(temp_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp_path, json_path)

    return {'t32': t32, 't33': t33, 't34': t34}


def load_previous(out_dir: str, algos: List[str], args) -> Tuple[Dict, int]:
    """
    Muat hasil dari eksekusi sebelumnya untuk dilanjutkan.

    Mengembalikan (results, jumlah_run_selesai). Bila tidak ada berkas
    yang cocok atau isinya tidak sesuai konfigurasi sekarang, kembalikan
    hasil kosong sehingga benchmark mulai dari awal.
    """
    path = os.path.join(out_dir, 'hasil_lengkap.json')
    if not os.path.exists(path):
        return {a: [] for a in algos}, 0

    try:
        with open(path, encoding='utf-8') as f:
            prev = json.load(f)
    except Exception as e:
        print("[resume] Gagal membaca %s (%s). Mulai dari awal." % (path, e))
        return {a: [] for a in algos}, 0

    prev_res = prev.get('results', {})

    # Algoritma harus sama persis; bila tidak, hasil tidak dapat digabung
    if set(prev_res.keys()) != set(algos):
        print("[resume] Daftar algoritma berbeda dari berkas sebelumnya. "
              "Mulai dari awal.")
        return {a: [] for a in algos}, 0

    # Jangan menggabungkan run dari eksperimen yang parameternya berubah.
    # `out`, `resume`, dan `verbose` tidak memengaruhi hasil numerik.
    previous_config = prev.get('config', {})
    current_config = vars(args)
    ignored = {'out', 'resume', 'verbose'}
    changed = []
    for key, value in current_config.items():
        if key in ignored:
            continue
        if key in previous_config and previous_config[key] != value:
            changed.append('%s: %r -> %r'
                           % (key, previous_config[key], value))
    if changed:
        print("[resume] Konfigurasi berbeda; hasil tidak digabung:")
        for item in changed:
            print("         %s" % item)
        print("[resume] Gunakan folder output baru atau ulangi dengan "
              "parameter yang sama.")
        return {a: [] for a in algos}, 0

    # Jumlah run yang LENGKAP: setiap algoritma harus punya run tersebut
    done = min(len(prev_res[a]) for a in algos)
    if done <= 0:
        return {a: [] for a in algos}, 0

    # Potong agar seluruh algoritma punya jumlah run yang sama
    results = {a: prev_res[a][:done] for a in algos}
    return results, done


def write_convergence_csv(path: str, results: Dict[str, List[Dict]],
                          algos: List[str]):
    """
    Simpan kurva konvergensi rata-rata seluruh run.

    Format siap dipakai membuat convergence curve pada laporan: kolom
    pertama iterasi, kolom berikutnya fitness rata-rata tiap algoritma.
    """
    max_len = max(max(len(r['convergence']) for r in results[a]) for a in algos)

    header = ['iteration'] + [ALGORITHMS[a][0] for a in algos]
    rows = [header]

    for it in range(max_len):
        row = [it]
        for a in algos:
            vals = []
            for r in results[a]:
                conv = r['convergence']
                # kurva yang lebih pendek (berhenti awal) dipertahankan pada
                # nilai terakhirnya agar rata-rata tidak bias ke bawah
                vals.append(conv[it] if it < len(conv) else conv[-1])
            row.append(round(sum(vals) / len(vals), 6))
        rows.append(row)

    write_csv(path, rows)


# ==================================================================
# MAIN
# ==================================================================

def main():
    ap = argparse.ArgumentParser(
        description='Benchmark komparatif algoritma penjadwalan shift kerja')

    ap.add_argument('--algos', default=','.join(DEFAULT_ORDER),
                    help='algoritma yang diuji, dipisah koma: %s'
                         % ','.join(ALGORITHMS))
    ap.add_argument('--baseline', default='hsa',
                    help='algoritma acuan untuk selisih dan uji Wilcoxon')
    ap.add_argument('--runs', type=int, default=10, help='jumlah run per algoritma')

    ap.add_argument('--personnel', type=int, default=50)
    ap.add_argument('--days',      type=int, default=30)
    ap.add_argument('--category',  default='high', choices=['low', 'medium', 'high'])
    ap.add_argument('--first-weekday', type=int, default=0, dest='first_weekday')

    ap.add_argument('--ni',  type=int, default=200, help='iterasi/generasi')
    ap.add_argument('--pop', type=int, default=20, help='HMS / ukuran populasi')
    ap.add_argument('--hmcr', type=float, default=0.90, help='Harmony Memory Considering Rate')
    ap.add_argument('--par',  type=float, default=0.35, help='Pitch Adjusting Rate')
    ap.add_argument('--bw',   type=float, default=0.30, help='Bandwidth')
    ap.add_argument('--local-search', type=int, default=10, dest='local_search',
                    help='hanya dipakai oleh hsa_plus (ablation)')
    ap.add_argument('--mlipir-rate',  type=float, default=0.5, dest='mlipir_rate')
    ap.add_argument('--fitness', default='paper',
                    choices=['paper', 'gated', 'legacy'],
                    help='paper: Mahlous & Mahlous (2023) Pers.(1), infeasible '
                         'bernilai negatif (default); '
                         'gated: feasible >=0.5, infeasible <0.5; '
                         'legacy: rumus lama 1-P/Pmax')
    ap.add_argument('--calib-samples', type=int, default=12, dest='calib_samples',
                    help='jumlah sampel untuk kalibrasi normalisasi')
    ap.add_argument('--vns-kmax', type=int, default=4, dest='vns_kmax',
                    help='jumlah struktur ketetanggaan VNS')
    ap.add_argument('--vns-rounds', type=int, default=2, dest='vns_rounds',
                    help='ronde local search per iterasi VNS')
    ap.add_argument('--pc', type=float, default=0.90, help='crossover rate (GA & NSGA-II)')
    ap.add_argument('--pm', type=float, default=0.10, help='mutation rate (GA & NSGA-II)')

    ap.add_argument('--seed',  type=int, default=42, help='seed dasar')
    ap.add_argument('--alpha', type=float, default=0.05)
    ap.add_argument('--out',   default='hasil', help='folder keluaran')
    ap.add_argument('--resume', action='store_true',
                    help='lanjutkan dari hasil di folder --out bila ada')
    ap.add_argument('--verbose', action='store_true',
                    help='tampilkan log tiap algoritma')

    args = ap.parse_args()

    algos = [a.strip() for a in args.algos.split(',') if a.strip()]
    for a in algos:
        if a not in ALGORITHMS:
            print("ERROR: algoritma '%s' tidak dikenal. Pilihan: %s"
                  % (a, ', '.join(ALGORITHMS)))
            sys.exit(1)
    if args.baseline not in algos:
        print("ERROR: baseline '%s' harus termasuk dalam --algos" % args.baseline)
        sys.exit(1)

    os.makedirs(args.out, exist_ok=True)
    C = K.make_constraints({})
    personnel, days = make_dataset(args.personnel, args.days, seed=args.seed)

    # Kalibrasi dilakukan SEKALI di sini, lalu dibagikan ke seluruh
    # algoritma dan seluruh run lewat variabel modul CALIBRATION.
    global CALIBRATION
    # Kalibrasi hanya diperlukan mode 'gated'; mode 'paper' tidak
    # menormalisasi sama sekali.
    if args.fitness == 'gated':
        CALIBRATION = calibrate_normalization(
            personnel, days, args.category, C=C,
            samples=args.calib_samples, seed=args.seed * 7 + 13)
    else:
        CALIBRATION = None

    sep = '=' * 76
    print("\n%s" % sep)
    print("  BENCHMARK KOMPARATIF - PENJADWALAN SHIFT KERJA")
    print("  %s" % ('-' * 72))
    print("  Algoritma  : %s" % ', '.join(ALGORITHMS[a][0] for a in algos))
    print("  Baseline   : %s" % ALGORITHMS[args.baseline][0])
    print("  Dataset    : %d personel, %d hari, kategori %s"
          % (args.personnel, days, args.category))
    print("  Anggaran   : NI=%d, populasi/HMS=%d" % (args.ni, args.pop))
    print("  Run        : %d kali per algoritma (seed %d..%d)"
          % (args.runs, args.seed, args.seed + args.runs - 1))
    print("  Fitness    : mode %s" % args.fitness)
    if CALIBRATION:
        print("               Pmax_hard=%.0f  Pmax_soft=%.0f (%d sampel)"
              % (CALIBRATION['hard'], CALIBRATION['soft'], args.calib_samples))
    print("  Keluaran   : %s/" % args.out)
    print("%s\n" % sep)

    # --- jalankan ------------------------------------------------
    if args.resume:
        results, done_runs = load_previous(args.out, algos, args)
        if done_runs:
            print("[resume] Melanjutkan dari %d run yang sudah selesai.\n"
                  % done_runs)
    else:
        results, done_runs = {a: [] for a in algos}, 0

    t_all = time.time()

    if done_runs >= args.runs:
        print("Seluruh %d run sudah selesai pada eksekusi sebelumnya.\n"
              % args.runs)

    for run in range(done_runs, args.runs):
        seed = args.seed + run
        print("[Run %d/%d]  seed=%d" % (run + 1, args.runs, seed))

        for a in algos:
            t0 = time.time()
            rec = run_once(a, args, C, personnel, days, seed,
                           quiet=not args.verbose)
            results[a].append(rec)

            extra = ''
            if a == 'nsga2':
                extra = '  [Pareto: %d solusi]' % rec.get('pareto_size', 0)

            print("   %-8s fitness=%.4f  hard=%-3d soft=%-4d  konv@%-4d  %5.1fs%s"
                  % (ALGORITHMS[a][0], rec['fitness'], rec['hard'], rec['soft'],
                     rec['converged_at'], time.time() - t0, extra))

        # --- SIMPAN SETIAP SELESAI SATU RUN ----------------------
        # Benchmark penuh memakan belasan jam. Menulis hasil di sini
        # memastikan pekerjaan tidak hilang bila proses terhenti di
        # tengah jalan; berkas yang sudah ada tetap dapat dipakai.
        tables = save_all(args.out, results, algos, args.baseline,
                          args.alpha, args, time.time() - t_all, run + 1)
        print("   [tersimpan: %d/%d run -> %s/]" % (run + 1, args.runs, args.out))
        print()

    total_time = time.time() - t_all

    # --- tabel akhir ---------------------------------------------
    tables = save_all(args.out, results, algos, args.baseline,
                      args.alpha, args, total_time, args.runs)
    t32, t33, t34 = tables['t32'], tables['t33'], tables['t34']

    print_table('TABEL 3.2 - Perbandingan fitness tiap run', t32)
    print_table('TABEL 3.3 - Rekapitulasi metrik', t33)
    print_table('TABEL 3.4 - Uji Wilcoxon Signed-Rank (baseline: %s)'
                % ALGORITHMS[args.baseline][0], t34)

    print("=" * 76)
    print("  SELESAI dalam %.1f detik (%.1f menit)"
          % (total_time, total_time / 60))
    print("  %s" % ('-' * 72))
    print("  Berkas keluaran di folder '%s':" % args.out)
    print("    tabel_3_2_fitness_per_run.csv  - fitness tiap run")
    print("    tabel_3_3_metrik.csv           - rekapitulasi metrik")
    print("    tabel_3_4_wilcoxon.csv         - uji statistik")
    print("    convergence_curve.csv          - kurva konvergensi rata-rata")
    print("    hasil_lengkap.json             - seluruh data mentah")
    print("=" * 76 + "\n")


if __name__ == '__main__':
    main()
