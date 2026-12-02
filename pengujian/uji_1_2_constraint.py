"""
Uji 1 dan 2: kepatuhan hard constraint dan kualitas soft constraint.

KMA (algoritma utama aplikasi) dijalankan pada ketiga pola kerja bawaan
(3 shift 24 jam, 2 shift, 1 shift harian) masing-masing R kali dengan seed
berbeda. Untuk setiap run dicatat:
  - jumlah pelanggaran hard per jenis dan apakah roster valid (hard = 0),
  - validasi silang independen (cuti/izin utuh, minimum personel, jeda shift),
  - fitness, penalti soft, dan pemerataan jam kerja serta shift malam
    (simpangan baku dan indeks Gini; 0 = merata sempurna).

Pemakaian:
    python pengujian/uji_1_2_constraint.py                 # 10 run per pola
    python pengujian/uji_1_2_constraint.py --runs 30 --ni 200
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as U

PATTERNS = ['tiga-shift', 'dua-shift', 'satu-shift']


def work(t):
    return U.run_one('kma', t['pola'], t['n'], t['days'], t['seed'], ni=t['ni'], pop=t['pop'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--runs', type=int, default=10)
    ap.add_argument('--personnel', type=int, default=30)
    ap.add_argument('--days', type=int, default=30)
    ap.add_argument('--ni', type=int, default=100)
    ap.add_argument('--pop', type=int, default=20)
    ap.add_argument('--seed', type=int, default=1000)
    ap.add_argument('--procs', type=int, default=0)
    a = ap.parse_args()
    tasks = [dict(pola=p, n=a.personnel, days=a.days, seed=a.seed + r, ni=a.ni, pop=a.pop)
             for p in PATTERNS for r in range(a.runs)]
    t0 = time.time()
    rows = U.parallel(tasks, work, a.procs or None)
    for r in rows:
        print('%-16s seed=%d fitness=%.4f hard=%d soft=%d %.0fs' % (
            r['pola'], r['seed'], r['fitness'], r['hard'], r['soft'], r['waktu_detik']))
    U.write_csv(os.path.join(U.OUT_DIR, 'uji1_2_per_run.csv'), rows)
    with open(os.path.join(U.OUT_DIR, 'uji1_2_mentah.json'), 'w', encoding='utf-8') as f:
        json.dump({'config': vars(a), 'rows': rows, 'total_detik': round(time.time() - t0, 1)}, f)
    print('Selesai dalam %.1f menit' % ((time.time() - t0) / 60))


if __name__ == '__main__':
    main()
