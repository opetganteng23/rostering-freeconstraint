"""
Uji 4: skalabilitas KMA terhadap jumlah personel dan panjang periode.

Kombinasi 10, 25, 50, 100 personel x 30, 60, 90 hari (1 sampai 3 bulan),
pola 3 shift 24 jam, R run per kombinasi (default 3). Dicatat waktu
komputasi, fitness, pelanggaran hard/soft, dan apakah roster valid.

Catatan: halaman web membatasi satu roster 7 sampai 31 hari (satu bulan).
Periode 60 dan 90 hari di sini memanggil mesin optimasi langsung untuk
mengukur batas kemampuannya.

Pemakaian:
    python pengujian/uji_4_skalabilitas.py
    python pengujian/uji_4_skalabilitas.py --sizes 10,25,50 --periods 30 --runs 5
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as U


def work(t):
    try:
        return U.run_one('kma', 'tiga-shift', t['n'], t['days'], t['seed'], ni=t['ni'], pop=t['pop'])
    except Exception as e:                       # catat kegagalan, jangan hentikan uji
        return {'personel': t['n'], 'hari': t['days'], 'seed': t['seed'], 'error': str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sizes', default='10,25,50,100')
    ap.add_argument('--periods', default='30,60,90')
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--ni', type=int, default=100)
    ap.add_argument('--pop', type=int, default=20)
    ap.add_argument('--seed', type=int, default=3000)
    ap.add_argument('--procs', type=int, default=0)
    a = ap.parse_args()
    sizes = [int(x) for x in a.sizes.split(',')]
    periods = [int(x) for x in a.periods.split(',')]
    # tugas terberat dulu supaya pembagian ke prosesor lebih rata
    tasks = sorted([dict(n=n, days=d, seed=a.seed + r, ni=a.ni, pop=a.pop)
                    for n in sizes for d in periods for r in range(a.runs)],
                   key=lambda t: -t['n'] * t['days'])
    t0 = time.time()
    rows = U.parallel(tasks, work, a.procs or None)
    rows.sort(key=lambda r: (r['personel'], r['hari'], r['seed']))
    for r in rows:
        print(r.get('personel'), r.get('hari'), r.get('fitness'), r.get('hard'), r.get('waktu_detik'), r.get('error', ''))
    U.write_csv(os.path.join(U.OUT_DIR, 'uji4_per_run.csv'), rows)
    with open(os.path.join(U.OUT_DIR, 'uji4_mentah.json'), 'w', encoding='utf-8') as f:
        json.dump({'config': vars(a), 'rows': rows, 'total_detik': round(time.time() - t0, 1)}, f)
    print('Selesai dalam %.1f menit' % ((time.time() - t0) / 60))


if __name__ == '__main__':
    main()
