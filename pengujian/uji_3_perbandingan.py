"""
Uji 3: perbandingan KMA dengan algoritma pembanding (HSA, GA, NSGA-II, VNS).

Setiap algoritma dijalankan R kali (default 30) pada dataset, pola kerja,
anggaran iterasi, dan ukuran populasi yang SAMA. Run ke-i memakai seed yang
sama di semua algoritma sehingga datanya berpasangan.

Statistik:
  - rata-rata, terbaik, terburuk, simpangan baku fitness, waktu rata-rata,
  - uji Friedman (semua algoritma sekaligus) dan peringkat rata-rata,
  - uji Wilcoxon signed-rank KMA vs tiap pembanding, dengan koreksi Holm.

Pemakaian:
    python pengujian/uji_3_perbandingan.py                       # 30 run
    python pengujian/uji_3_perbandingan.py --runs 10 --ni 400 --tag _ni400
"""
import argparse, json, math, os, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as U

ALGOS = ['kma', 'hsa', 'ga', 'nsga2', 'vns']


def work(t):
    return U.run_one(t['algo'], t['pola'], t['n'], t['days'], t['seed'], ni=t['ni'], pop=t['pop'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--runs', type=int, default=30)
    ap.add_argument('--pattern', default='tiga-shift')
    ap.add_argument('--personnel', type=int, default=30)
    ap.add_argument('--days', type=int, default=30)
    ap.add_argument('--ni', type=int, default=100)
    ap.add_argument('--pop', type=int, default=20)
    ap.add_argument('--seed', type=int, default=2000)
    ap.add_argument('--procs', type=int, default=0)
    ap.add_argument('--tag', default='', help='akhiran nama file hasil, mis. _ni400')
    a = ap.parse_args()
    tasks = [dict(algo=al, pola=a.pattern, n=a.personnel, days=a.days, seed=a.seed + r,
                  ni=a.ni, pop=a.pop, run=r + 1) for r in range(a.runs) for al in ALGOS]
    t0 = time.time()
    rows = U.parallel(tasks, work, a.procs or None)
    for t, r in zip(tasks, rows):
        r['run'] = t['run']
    U.write_csv(os.path.join(U.OUT_DIR, 'uji3%s_per_run.csv' % a.tag), rows)
    with open(os.path.join(U.OUT_DIR, 'uji3%s_mentah.json' % a.tag), 'w', encoding='utf-8') as f:
        json.dump({'config': vars(a), 'rows': rows, 'total_detik': round(time.time() - t0, 1)}, f)
    import statistik
    statistik.uji3_tables(rows, ALGOS, prefix='uji3' + a.tag)
    print('Selesai dalam %.1f menit' % ((time.time() - t0) / 60))


if __name__ == '__main__':
    main()
