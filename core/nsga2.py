"""
NSGA-II (Non-dominated Sorting Genetic Algorithm II) untuk rostering shift kerja.

Deb, Pratap, Agarwal & Meyarivan (2002). A Fast and Elitist Multiobjective
Genetic Algorithm: NSGA-II. IEEE Transactions on Evolutionary Computation,
6(2), 182-197.

Peran dalam penelitian ini: baseline multi-objective. Berbeda dengan HSA
yang menggabungkan hard dan soft constraint ke satu nilai fitness skalar,
NSGA-II memperlakukan keduanya sebagai dua tujuan terpisah yang
dioptimalkan bersamaan:

    f1 = jumlah pelanggaran hard constraint   (minimasi)
    f2 = total penalti soft constraint         (minimasi)

Hasil akhirnya adalah Pareto front, yaitu himpunan solusi yang tidak
saling mendominasi. Untuk tabel perbandingan yang membutuhkan satu angka
per run, satu solusi dipilih dari front memakai aturan lexicographic yang
SAMA dengan HSA (hard dulu, baru soft). Pareto front lengkap tetap
disimpan di self.pareto_front untuk analisis tambahan.

Komponen utama NSGA-II:
  1. Fast non-dominated sorting  - kelompokkan populasi ke front F1, F2, ...
  2. Crowding distance           - jaga keragaman dalam satu front
  3. Crowded tournament selection- pilih induk berdasar rank lalu crowding
  4. Elitist survival            - gabung induk+anak, ambil N terbaik
"""

import random
import time
from typing import List, Tuple, Dict

from .base import BaseOptimizer
from .constraints import (
    Personnel, RosterSolution,
    NON_WORK, OFF,
    full_repair, compute_protected_days, safe_to_assign,
)


class NSGA2Optimizer(BaseOptimizer):

    name  = 'NSGA-II'
    label = 'Non-dominated Sorting Genetic Algorithm II'

    def __init__(self,
                 pop_size:       int   = 20,
                 ni:             int   = 400,
                 crossover_rate: float = 0.90,
                 mutation_rate:  float = 0.10,
                 tournament_k:   int   = 2,
                 **kwargs):
        super().__init__(ni=ni, **kwargs)

        self.POP  = pop_size
        self.PC   = crossover_rate
        self.PM   = mutation_rate
        self.TK   = tournament_k

        # Populasi dan nilai tujuannya berjalan sejajar (indeks sama)
        self.population: List[RosterSolution]    = []
        self.obj_values: List[Tuple[float, float]] = []
        self.pareto_front: List[Dict]            = []

    # ==============================================================
    # KOMPONEN 1: FAST NON-DOMINATED SORTING
    # ==============================================================

    @staticmethod
    def _dominates(a: Tuple[float, float], b: Tuple[float, float]) -> bool:
        """
        Solusi a mendominasi b bila a tidak lebih buruk di SEMUA tujuan
        dan lebih baik di SETIDAKNYA SATU tujuan.
        """
        return (a[0] <= b[0] and a[1] <= b[1]) and (a[0] < b[0] or a[1] < b[1])

    def _fast_nondominated_sort(self,
                                objs: List[Tuple[float, float]]) -> List[List[int]]:
        """
        Kelompokkan indeks solusi ke dalam front berdasarkan dominasi.

        Mengembalikan list of front: fronts[0] adalah Pareto front
        (tidak didominasi siapa pun), fronts[1] didominasi hanya oleh
        anggota fronts[0], dan seterusnya.
        """
        n = len(objs)
        dominated_by: List[List[int]] = [[] for _ in range(n)]  # siapa yang didominasi i
        domination_count = [0] * n                              # berapa yang mendominasi i

        for i in range(n):
            for j in range(i + 1, n):
                if self._dominates(objs[i], objs[j]):
                    dominated_by[i].append(j)
                    domination_count[j] += 1
                elif self._dominates(objs[j], objs[i]):
                    dominated_by[j].append(i)
                    domination_count[i] += 1

        fronts: List[List[int]] = []
        current = [i for i in range(n) if domination_count[i] == 0]

        while current:
            fronts.append(current)
            nxt = []
            for i in current:
                for j in dominated_by[i]:
                    domination_count[j] -= 1
                    if domination_count[j] == 0:
                        nxt.append(j)
            current = nxt

        return fronts

    # ==============================================================
    # KOMPONEN 2: CROWDING DISTANCE
    # ==============================================================

    @staticmethod
    def _crowding_distance(front: List[int],
                           objs: List[Tuple[float, float]]) -> Dict[int, float]:
        """
        Ukur kepadatan tetangga tiap solusi dalam satu front.

        Solusi di ujung front (nilai tujuan ekstrem) diberi jarak tak
        hingga agar selalu dipertahankan. Solusi di area padat mendapat
        jarak kecil sehingga cenderung tersingkir, menjaga sebaran front.
        """
        dist = {i: 0.0 for i in front}
        if len(front) <= 2:
            return {i: float('inf') for i in front}

        for m in range(2):      # dua tujuan: f1 dan f2
            ordered = sorted(front, key=lambda i: objs[i][m])
            fmin = objs[ordered[0]][m]
            fmax = objs[ordered[-1]][m]

            dist[ordered[0]]  = float('inf')
            dist[ordered[-1]] = float('inf')

            span = fmax - fmin
            if span <= 0:
                continue

            for k in range(1, len(ordered) - 1):
                prev_v = objs[ordered[k - 1]][m]
                next_v = objs[ordered[k + 1]][m]
                dist[ordered[k]] += (next_v - prev_v) / span

        return dist

    # ==============================================================
    # KOMPONEN 3: CROWDED TOURNAMENT SELECTION
    # ==============================================================

    def _tournament(self, ranks: Dict[int, int],
                    crowd: Dict[int, float]) -> int:
        """
        Pilih satu induk: rank lebih kecil menang; bila rank sama,
        crowding distance lebih besar menang (lebih menjaga keragaman).
        """
        best = random.randrange(len(self.population))
        for _ in range(self.TK - 1):
            cand = random.randrange(len(self.population))
            if ranks[cand] < ranks[best]:
                best = cand
            elif ranks[cand] == ranks[best] and crowd.get(cand, 0.0) > crowd.get(best, 0.0):
                best = cand
        return best

    # ==============================================================
    # OPERATOR GENETIK
    # ==============================================================

    # Crossover TIDAK didefinisikan ulang: dipakai dari BaseOptimizer
    # agar identik dengan yang dipakai GA.

    def _make_offspring(self, ranks: Dict[int, int],
                        crowd: Dict[int, float]) -> RosterSolution:
        """Bangkitkan satu anak lewat seleksi -> crossover -> mutasi."""
        ia = self._tournament(ranks, crowd)

        if random.random() < self.PC:
            ib = self._tournament(ranks, crowd)
            child = self.crossover(self.population[ia], self.population[ib])
        else:
            child = self.population[ia].clone()

        return self.mutate(child, rate=self.PM)

    # ==============================================================
    # SELEKSI SOLUSI TUNGGAL DARI PARETO FRONT
    # ==============================================================

    def _select_from_front(self, front: List[int]
                           ) -> Tuple[RosterSolution, float, Tuple]:
        """
        Ambil satu wakil dari Pareto front untuk pelaporan komparatif.

        Memakai kunci lexicographic yang identik dengan HSA/KMA sehingga
        seluruh algoritma dinilai dengan kriteria yang sama persis.
        """
        best_i, best_sc, best_fit = None, None, 0.0
        for i in front:
            sc, fit, _ = self.score(self.population[i])
            if best_sc is None or sc < best_sc:
                best_i, best_sc, best_fit = i, sc, fit
        return self.population[best_i].clone(), best_fit, best_sc

    def _snapshot_pareto(self, front: List[int]):
        """Simpan Pareto front akhir untuk analisis di laporan."""
        self.pareto_front = []
        for i in front:
            f1, f2 = self.obj_values[i]
            sc, fit, _ = self.score(self.population[i])
            self.pareto_front.append({
                'hard_violations': int(f1),
                'soft_penalty':    round(f2, 4),
                'soft_violations': sc[1],
                'fitness':         round(fit, 4),
            })
        self.pareto_front.sort(key=lambda r: (r['hard_violations'], r['soft_penalty']))

    # ==============================================================
    # MAIN LOOP
    # ==============================================================

    def optimize(self, personnel: List[Personnel], days: int,
                 category: str, progress_callback=None
                 ) -> Tuple[RosterSolution, List[float]]:

        t_start = time.time()
        self._prepare(personnel, days, category)

        sep = '=' * 68
        print("\n%s" % sep)
        print("  NSGA-II - AILO Rostering (Multi-Objective)")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Profil: %s"
              % (len(personnel), days, category.upper()))
        print("  POP=%d  Pc=%.2f  Pm=%.2f  Generasi=%d"
              % (self.POP, self.PC, self.PM, self.NI))
        print("  Tujuan: f1=hard violations, f2=soft penalty (keduanya minimasi)")
        print("%s\n" % sep)

        # --- inisialisasi populasi --------------------------------
        print("[NSGA-II] Inisialisasi populasi...")
        self.population = []
        self.obj_values = []
        for i in range(self.POP):
            sol = self.random_solution(personnel, days, category, seed=i * 7 + 1)
            self.population.append(sol)
            self.obj_values.append(self.objectives(sol))

        fronts = self._fast_nondominated_sort(self.obj_values)
        best_sol, best_fit, best_sc = self._select_from_front(fronts[0])
        print("[NSGA-II]   Terbaik : fitness=%.4f  hard=%d  soft=%d  |Pareto|=%d"
              % (best_fit, best_sc[0], best_sc[1], len(fronts[0])))

        self._record(0, best_fit, best_sc, 'init')

        print("[NSGA-II] Evolusi (%d generasi)..." % self.NI)
        print("[NSGA-II] %5s | %8s | %6s | %6s | %7s | %s"
              % ('Gen', 'Fitness', 'Hard', 'Soft', 'Pareto', 'Catatan'))

        for gen in range(self.NI):
            # rank & crowding untuk seleksi induk
            ranks: Dict[int, int]   = {}
            crowd: Dict[int, float] = {}
            for r, fr in enumerate(fronts):
                cd = self._crowding_distance(fr, self.obj_values)
                for i in fr:
                    ranks[i] = r
                    crowd[i] = cd[i]

            # --- bangkitkan offspring ----------------------------
            offspring, off_objs = [], []
            for _ in range(self.POP):
                child = self._make_offspring(ranks, crowd)
                offspring.append(child)
                off_objs.append(self.objectives(child))

            # --- KOMPONEN 4: elitist survival --------------------
            # Gabungkan induk + anak, lalu ambil POP terbaik berdasar
            # rank front; front terakhir dipotong pakai crowding distance.
            merged      = self.population + offspring
            merged_objs = self.obj_values + off_objs
            merged_fronts = self._fast_nondominated_sort(merged_objs)

            new_pop, new_objs = [], []
            for fr in merged_fronts:
                if len(new_pop) + len(fr) <= self.POP:
                    for i in fr:
                        new_pop.append(merged[i])
                        new_objs.append(merged_objs[i])
                else:
                    # front ini tidak muat seluruhnya: prioritaskan yang
                    # crowding distance-nya besar agar front tetap menyebar
                    cd = self._crowding_distance(fr, merged_objs)
                    ordered = sorted(fr, key=lambda i: -cd[i])
                    for i in ordered[:self.POP - len(new_pop)]:
                        new_pop.append(merged[i])
                        new_objs.append(merged_objs[i])
                    break

            self.population = new_pop
            self.obj_values = new_objs

            fronts = self._fast_nondominated_sort(self.obj_values)
            cand_sol, cand_fit, cand_sc = self._select_from_front(fronts[0])

            note = ''
            if cand_sc < best_sc:
                best_sol, best_fit, best_sc = cand_sol, cand_fit, cand_sc
                self.converged_at = gen + 1
                note = '*'

            self._record(gen + 1, best_fit, best_sc, note)
            self._emit(progress_callback, gen + 1, best_fit, best_sc)

            if note or gen % 25 == 0:
                print("[NSGA-II] %5d | %8.4f | %6d | %6d | %7d | %s"
                      % (gen + 1, best_fit, best_sc[0], best_sc[1],
                         len(fronts[0]), note))

            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[NSGA-II] * Zero hard violation & target fitness tercapai "
                      "pada generasi %d" % (gen + 1))
                break

        self._snapshot_pareto(fronts[0])
        self.elapsed = time.time() - t_start

        _, final_viol = self.eval.evaluate(best_sol)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR - NSGA-II")
        print("  %s" % ('-' * 64))
        print("  Fitness            : %.4f (%.1f%%)" % (best_fit, best_fit * 100))
        print("  Hard violations    : %d" % best_sc[0])
        print("  Soft violations    : %d" % best_sc[1])
        print("  Ukuran Pareto front: %d" % len(self.pareto_front))
        print("  Waktu              : %.1f detik" % self.elapsed)
        print("  %s" % ('-' * 64))
        for k in self.eval.HARD_KEYS:
            print("  [Hard] %-18s : %d" % (k, vs.get(k, 0)))
        for k in self.eval.SOFT_KEYS:
            print("  [Soft] %-18s : %d" % (k, vs.get(k, 0)))
        print("%s\n" % sep)

        return best_sol, self.convergence_history
