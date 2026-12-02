"""
Perhitungan statistik untuk Uji 3: ringkasan, Friedman, dan Wilcoxon + Holm.

Bila scipy terpasang, p-value diambil dari scipy. Bila tidak, dipakai
perhitungan manual (aproksimasi normal untuk Wilcoxon, chi-kuadrat untuk
Friedman) sehingga skrip tetap jalan tanpa pustaka tambahan.
"""
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as U

try:
    from scipy import stats as SS
except Exception:            # pragma: no cover
    SS = None


def _rank(vals):
    """Peringkat rata-rata (1 = terkecil), nilai kembar dirata-rata."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def _chi2_sf(x, df):
    if SS is not None:
        return float(SS.chi2.sf(x, df))
    if df % 2 == 0:                       # bentuk tertutup untuk df genap
        h = x / 2.0
        return math.exp(-h) * sum(h ** i / math.factorial(i) for i in range(df // 2))
    # Wilson-Hilferty
    z = ((x / df) ** (1 / 3) - (1 - 2 / (9 * df))) / math.sqrt(2 / (9 * df))
    return 0.5 * math.erfc(z / math.sqrt(2))


def friedman(matrix):
    """matrix[run][algo] = fitness (lebih besar lebih baik). Peringkat 1 = terbaik."""
    n, k = len(matrix), len(matrix[0])
    ranks = [_rank([-v for v in row]) for row in matrix]
    mean_rank = [sum(r[j] for r in ranks) / n for j in range(k)]
    chi2 = 12 * n / (k * (k + 1)) * sum((R - (k + 1) / 2) ** 2 for R in mean_rank)
    p = _chi2_sf(chi2, k - 1)
    if SS is not None:
        cols = [[row[j] for row in matrix] for j in range(k)]
        try:
            chi2, p = SS.friedmanchisquare(*cols)
            chi2, p = float(chi2), float(p)
        except ValueError:
            pass
    return {'chi2': chi2, 'df': k - 1, 'p': p, 'mean_rank': mean_rank}


def wilcoxon(x, y):
    """Wilcoxon signed-rank dua sisi untuk data berpasangan x vs y."""
    d = [b - a for a, b in zip(x, y)]
    nz = [v for v in d if v != 0]
    n = len(nz)
    if n == 0:
        return {'n': 0, 'w_plus': 0, 'w_minus': 0, 'W': 0, 'z': 0.0, 'p': 1.0}
    r = _rank([abs(v) for v in nz])
    wp = sum(rr for rr, v in zip(r, nz) if v > 0)
    wm = sum(rr for rr, v in zip(r, nz) if v < 0)
    W = min(wp, wm)
    mu = n * (n + 1) / 4
    sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = (W - mu) / sd if sd else 0.0
    p = math.erfc(abs(z) / math.sqrt(2))
    if SS is not None:
        try:
            p = float(SS.wilcoxon(x, y).pvalue)
        except ValueError:
            pass
    return {'n': n, 'w_plus': wp, 'w_minus': wm, 'W': W, 'z': z, 'p': p}


def holm(pvals):
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    adj = [0.0] * len(pvals)
    running = 0.0
    m = len(pvals)
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        adj[i] = running
    return adj


def uji3_tables(rows, algos, alpha=0.05, prefix='uji3'):
    """Hitung dan tulis tabel ringkasan Uji 3 ke folder hasil/."""
    labels = [U.ALGO_LABEL[a] for a in algos]
    by = {l: sorted([r for r in rows if r['algoritma'] == l], key=lambda r: r['seed']) for l in labels}
    n = min(len(v) for v in by.values())

    summary = []
    for l in labels:
        f = [r['fitness'] for r in by[l][:n]]
        summary.append({
            'Algoritma': l, 'Run': n,
            'Fitness rata-rata': round(statistics.mean(f), 4),
            'Fitness terbaik': round(max(f), 4),
            'Fitness terburuk': round(min(f), 4),
            'Simpangan baku': round(statistics.pstdev(f), 4),
            'Run valid (hard=0)': sum(r['valid'] for r in by[l][:n]),
            'Hard rata-rata': round(statistics.mean(r['hard'] for r in by[l][:n]), 2),
            'Soft rata-rata': round(statistics.mean(r['soft'] for r in by[l][:n]), 2),
            'Penalti soft rata-rata': round(statistics.mean(r['penalti_soft'] for r in by[l][:n]), 2),
            'Std jam kerja': round(statistics.mean(r['jam_std'] for r in by[l][:n]), 3),
            'Gini jam kerja': round(statistics.mean(r['jam_gini'] for r in by[l][:n]), 4),
            'Std shift malam': round(statistics.mean(r['malam_std'] for r in by[l][:n]), 3),
            'Konvergen di iterasi': round(statistics.mean(r['konvergen_iter'] for r in by[l][:n]), 1),
            'Waktu rata-rata (detik)': round(statistics.mean(r['waktu_detik'] for r in by[l][:n]), 2),
        })

    matrix = [[by[l][i]['fitness'] for l in labels] for i in range(n)]
    fr = friedman(matrix)
    for s, mr in zip(summary, fr['mean_rank']):
        s['Peringkat Friedman'] = round(mr, 3)

    base = labels[0]
    tests = []
    for l in labels[1:]:
        w = wilcoxon([r['fitness'] for r in by[base][:n]], [r['fitness'] for r in by[l][:n]])
        better = sum(1 for a, b in zip(by[base][:n], by[l][:n]) if a['fitness'] > b['fitness'])
        tests.append({'Perbandingan': '%s vs %s' % (base, l), 'N': w['n'],
                      '%s lebih baik (run)' % base: better,
                      'W+': round(w['w_plus'], 1), 'W-': round(w['w_minus'], 1), 'W': round(w['W'], 1),
                      'Z': round(w['z'], 4), 'p-value': w['p']})
    adj = holm([t['p-value'] for t in tests])
    for t, pa in zip(tests, adj):
        t['p-value'] = float('%.6g' % t['p-value'])
        t['p Holm'] = float('%.6g' % pa)
        diff = statistics.mean(r['fitness'] for r in by[base][:n]) - \
            statistics.mean(r['fitness'] for r in by[t['Perbandingan'].split(' vs ')[1]][:n])
        if pa >= alpha:
            t['Kesimpulan'] = 'Tidak berbeda signifikan'
        else:
            t['Kesimpulan'] = '%s signifikan lebih %s' % (base, 'baik' if diff > 0 else 'buruk')

    friedman_row = [{'Uji': 'Friedman', 'Chi-kuadrat': round(fr['chi2'], 4), 'df': fr['df'],
                     'p-value': float('%.6g' % fr['p']),
                     'Kesimpulan': 'Ada perbedaan signifikan antar algoritma' if fr['p'] < alpha
                     else 'Tidak ada perbedaan signifikan'}]

    # kurva konvergensi rata-rata
    curve = []
    L = max(len(r['kurva']) for r in rows if r.get('kurva'))
    for it in range(L):
        row = {'iterasi': it + 1}
        for l in labels:
            vals = [(r['kurva'][it] if it < len(r['kurva']) else r['kurva'][-1]) for r in by[l][:n] if r['kurva']]
            row[l] = round(sum(vals) / len(vals), 6) if vals else ''
        curve.append(row)

    U.write_csv(os.path.join(U.OUT_DIR, prefix + '_ringkasan.csv'), summary)
    U.write_csv(os.path.join(U.OUT_DIR, prefix + '_wilcoxon.csv'), tests)
    U.write_csv(os.path.join(U.OUT_DIR, prefix + '_friedman.csv'), friedman_row)
    U.write_csv(os.path.join(U.OUT_DIR, prefix + '_konvergensi.csv'), curve)
    return summary, tests, friedman_row, curve
