"""
Genetic Algorithm (GA) klasik untuk rostering shift kerja.

Holland (1975). Adaptation in Natural and Artificial Systems.
Goldberg (1989). Genetic Algorithms in Search, Optimization and
Machine Learning. Addison-Wesley.

PERAN DALAM PENELITIAN
----------------------
GA berpasangan dengan NSGA-II sebagai studi ablation seleksi. Keduanya
memakai OPERATOR GENETIK YANG SAMA PERSIS - uniform crossover per personel
dan mutasi terarah, keduanya diwarisi dari `BaseOptimizer`:

    GA       : seleksi turnamen berdasar FITNESS SKALAR tunggal
    NSGA-II  : seleksi berdasar non-dominated sorting + crowding distance

Karena operatornya identik, selisih hasil antara keduanya mengisolasi
kontribusi mekanisme seleksi multi-objective. Ini menjawab pertanyaan
"apakah memperlakukan hard dan soft sebagai dua tujuan terpisah benar-benar
membantu, atau cukup satu fitness skalar saja?"

SIKLUS GA KANONIK
-----------------
    Step 1  Inisialisasi populasi secara acak
    Step 2  Evaluasi fitness tiap individu
    Step 3  Seleksi induk lewat turnamen
    Step 4  Crossover dengan probabilitas Pc
    Step 5  Mutasi dengan probabilitas Pm
    Step 6  Elitisme: individu terbaik dibawa utuh ke generasi berikutnya
    Step 7  Ulangi dari Step 2 hingga kriteria berhenti

Tidak ada local search, tidak ada polishing, tidak ada restart - sejalan
dengan HSA murni yang juga dijaga tetap kanonik.
"""

import random
import time
from typing import List, Tuple, Dict

from .base import BaseOptimizer
from .constraints import Personnel, RosterSolution


class GeneticAlgorithmOptimizer(BaseOptimizer):

    name  = 'GA'
    label = 'Genetic Algorithm (klasik)'

    def __init__(self,
                 pop_size:       int   = 20,
                 ni:             int   = 400,
                 crossover_rate: float = 0.90,
                 mutation_rate:  float = 0.10,
                 tournament_k:   int   = 3,
                 elite_count:    int   = 2,
                 **kwargs):
        super().__init__(ni=ni, **kwargs)

        self.POP   = pop_size
        self.PC    = crossover_rate      # probabilitas crossover
        self.PM    = mutation_rate       # probabilitas mutasi per sel
        self.TK    = tournament_k        # ukuran turnamen
        self.ELITE = max(0, min(elite_count, pop_size - 1))

        self.population: List[RosterSolution] = []
        self.fitness:    List[float]          = []
        self.scores:     List[Tuple]          = []

    # ==============================================================
    # POPULASI
    # ==============================================================

    def _evaluate_pop(self):
        """Hitung skor seluruh populasi, lalu urutkan dari terbaik."""
        self.fitness, self.scores = [], []
        for sol in self.population:
            sc, fit, _ = self.score(sol)
            self.fitness.append(fit)
            self.scores.append(sc)
        self._sort_pop()

    def _sort_pop(self):
        """
        Urutkan populasi menaik berdasarkan skor lexicographic.

        Kunci pengurutan sama dengan seluruh optimizer lain: hard dulu,
        lalu soft, baru fitness. Indeks 0 selalu individu terbaik.
        """
        order = sorted(range(len(self.scores)), key=lambda i: self.scores[i])
        self.population = [self.population[i] for i in order]
        self.fitness    = [self.fitness[i]    for i in order]
        self.scores     = [self.scores[i]     for i in order]

    # ==============================================================
    # STEP 3: SELEKSI TURNAMEN
    # ==============================================================

    def _tournament(self) -> RosterSolution:
        """
        Pilih satu induk lewat turnamen berukuran TK.

        Beberapa individu diambil acak, yang skornya terbaik menang.
        Inilah pembeda utama dari NSGA-II: penilaian memakai SATU kunci
        skalar (lexicographic hard-soft-fitness), bukan rank front dan
        crowding distance.

        Ukuran turnamen mengendalikan tekanan seleksi: makin besar TK,
        makin besar peluang individu kuat terpilih, dan makin cepat
        populasi menyeragam.
        """
        best = random.randrange(len(self.population))
        for _ in range(self.TK - 1):
            cand = random.randrange(len(self.population))
            if self.scores[cand] < self.scores[best]:
                best = cand
        return self.population[best]

    # ==============================================================
    # STEP 4-5: REPRODUKSI
    # ==============================================================

    def _make_offspring(self) -> RosterSolution:
        """
        Bangkitkan satu anak: seleksi -> crossover -> mutasi.

        Operator crossover dan mutate diwarisi dari BaseOptimizer,
        sehingga identik dengan yang dipakai NSGA-II.
        """
        parent_a = self._tournament()

        if random.random() < self.PC:
            parent_b = self._tournament()
            child = self.crossover(parent_a, parent_b)
        else:
            child = parent_a.clone()

        return self.mutate(child, rate=self.PM)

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
        print("  GENETIC ALGORITHM (KLASIK) - AILO Rostering")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Profil: %s"
              % (len(personnel), days, category.upper()))
        print("  POP=%d  Pc=%.2f  Pm=%.2f  Turnamen=%d  Elit=%d  Generasi=%d"
              % (self.POP, self.PC, self.PM, self.TK, self.ELITE, self.NI))
        print("  Seleksi: turnamen berbasis fitness skalar tunggal")
        print("%s\n" % sep)

        # --- Step 1: inisialisasi ---------------------------------
        print("[GA] Step 1: Inisialisasi populasi...")
        self.population = [
            self.random_solution(personnel, days, category, seed=i * 7 + 1)
            for i in range(self.POP)
        ]

        # --- Step 2: evaluasi -------------------------------------
        self._evaluate_pop()

        best_sol = self.population[0].clone()
        best_fit = self.fitness[0]
        best_sc  = self.scores[0]
        print("[GA]   Terbaik : fitness=%.4f  hard=%d  soft=%d"
              % (best_fit, best_sc[0], best_sc[1]))

        self._record(0, best_fit, best_sc, 'init')

        print("[GA] Step 3-7: Evolusi (%d generasi)..." % self.NI)
        print("[GA] %5s | %8s | %6s | %6s | %s"
              % ('Gen', 'Fitness', 'Hard', 'Soft', 'Catatan'))

        for gen in range(self.NI):
            # --- Step 6: elitisme ---------------------------------
            # Individu terbaik dibawa utuh tanpa diubah, sehingga solusi
            # terbaik tidak pernah hilang akibat keacakan reproduksi.
            new_pop = [self.population[i].clone()
                       for i in range(self.ELITE)]

            # --- Step 3-5: isi sisa populasi dengan keturunan ------
            while len(new_pop) < self.POP:
                new_pop.append(self._make_offspring())

            self.population = new_pop
            self._evaluate_pop()

            note = ''
            if self.scores[0] < best_sc:
                best_sol = self.population[0].clone()
                best_fit = self.fitness[0]
                best_sc  = self.scores[0]
                self.converged_at = gen + 1
                note = '*'

            self._record(gen + 1, best_fit, best_sc, note)
            self._emit(progress_callback, gen + 1, best_fit, best_sc)

            if note or gen % 25 == 0:
                print("[GA] %5d | %8.4f | %6d | %6d | %s"
                      % (gen + 1, best_fit, best_sc[0], best_sc[1], note))

            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[GA] * Zero hard violation & target fitness tercapai "
                      "pada generasi %d" % (gen + 1))
                break

        self.elapsed = time.time() - t_start

        _, final_viol = self.eval.evaluate(best_sol)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR - GA")
        print("  %s" % ('-' * 64))
        print("  Fitness            : %.4f (%.1f%%)" % (best_fit, best_fit * 100))
        print("  Hard violations    : %d" % best_sc[0])
        print("  Soft violations    : %d" % best_sc[1])
        print("  Waktu              : %.1f detik" % self.elapsed)
        print("  %s" % ('-' * 64))
        for k in self.eval.HARD_KEYS:
            print("  [Hard] %-18s : %d" % (k, vs.get(k, 0)))
        for k in self.eval.SOFT_KEYS:
            print("  [Soft] %-18s : %d" % (k, vs.get(k, 0)))
        print("%s\n" % sep)

        return best_sol, self.convergence_history
