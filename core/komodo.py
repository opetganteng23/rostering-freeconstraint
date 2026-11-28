"""
Komodo Mlipir Algorithm (KMA) untuk rostering ATC.

Suyanto, Ariyanto & Ariyanto (2022). Komodo Mlipir Algorithm.
Applied Soft Computing, 114, 108043.

KMA membagi populasi menjadi tiga kelompok berdasarkan kualitas, masing
masing dengan strategi gerakan berbeda:

  1. Big males  (kualitas tinggi)  - HILE: high-exploitation low-exploration.
     Saling tarik-menarik; big male berkualitas rendah selalu tertarik ke
     yang lebih baik (eksploitasi), sedangkan yang tertinggi boleh menjauh
     dengan probabilitas 0.5 (eksplorasi terbatas).

  2. Female     (kualitas menengah)- MIME: medium-exploitation medium-exploration.
     Dengan probabilitas 0.5 kawin dengan big male terbaik (eksploitasi),
     selebihnya partenogenesis yaitu mutasi mandiri (eksplorasi).

  3. Small males(kualitas rendah)  - LIHE: low-exploitation high-exploration.
     Gerakan "mlipir": mengikuti big male hanya pada SEBAGIAN dimensi,
     dipilih dengan probabilitas mlipir rate d.

ADAPTASI KE RUANG DISKRIT
-------------------------
KMA asli bekerja pada vektor bilangan real, dengan gerakan berupa
penjumlahan vektor w = r*(k_j - k_i). Roster ATC adalah matriks kategorikal
(shift ID per personel per hari), sehingga "selisih dua posisi" tidak
terdefinisi secara aritmetika.

Selisih diterjemahkan menjadi HIMPUNAN SEL YANG BERBEDA antara dua solusi.
Bergerak ke arah solusi lain berarti menyalin sebagian sel berbeda itu,
dengan proporsi r yang diacak - analog langsung dari faktor r pada rumus
asli. Menjauh berarti mengacak sel-sel berbeda tersebut ke nilai valid
lain. Mlipir rate d mengendalikan proporsi dimensi (sel) yang diikuti,
persis seperti perannya pada rumus asli.
"""

import random
import time
from typing import List, Tuple, Dict

from .base import BaseOptimizer
from .constraints import (
    ATCPersonnel, RosterSolution,
    NON_WORK, OFF,
    full_repair, compute_protected_days, safe_to_assign,
)


class KomodoMlipirOptimizer(BaseOptimizer):

    name  = 'KMA'
    label = 'Komodo Mlipir Algorithm'

    def __init__(self,
                 pop_size:     int   = 20,
                 ni:           int   = 400,
                 big_portion:  float = 0.5,
                 mlipir_rate:  float = 0.5,
                 partheno_radius: float = 0.10,
                 adapt_pop:    bool  = True,
                 pop_min:      int   = 8,
                 pop_max:      int   = 40,
                 pop_step:     int   = 2,
                 **kwargs):
        super().__init__(ni=ni, **kwargs)

        self.POP = pop_size
        self.P   = big_portion       # portion p pada paper
        self.D   = mlipir_rate       # mlipir rate d pada paper
        self.PARTHENO_RADIUS = partheno_radius

        self.adapt_pop = adapt_pop
        self.POP_MIN   = pop_min
        self.POP_MAX   = pop_max
        self.POP_STEP  = pop_step

        self.population: List[RosterSolution] = []
        self.pop_scores: List[Tuple]          = []
        self.pop_fits:   List[float]          = []
        # riwayat perbaikan fitness untuk skema adaptasi populasi (Eq. 10)
        self._fit_trace: List[float] = []

    # ==============================================================
    # PENGELOLAAN POPULASI
    # ==============================================================

    def _evaluate_pop(self):
        """Hitung ulang skor seluruh populasi lalu urutkan dari terbaik."""
        self.pop_scores, self.pop_fits = [], []
        for sol in self.population:
            sc, fit, _ = self.score(sol)
            self.pop_scores.append(sc)
            self.pop_fits.append(fit)
        self._sort_pop()

    def _sort_pop(self):
        """Urutkan populasi menaik berdasarkan skor lexicographic (terbaik dulu)."""
        order = sorted(range(len(self.pop_scores)),
                       key=lambda i: self.pop_scores[i])
        self.population = [self.population[i] for i in order]
        self.pop_scores = [self.pop_scores[i] for i in order]
        self.pop_fits   = [self.pop_fits[i]   for i in order]

    def _split_groups(self) -> Tuple[List[int], int, List[int]]:
        """
        Bagi populasi ke tiga kelompok sesuai Eq. (1) dan (2) pada paper.

        Mengembalikan (indeks big males, indeks female, indeks small males).
        Paper mensyaratkan minimal dua big male agar interaksi HILE
        bermakna, dan minimal satu small male agar LIHE tetap berjalan.
        """
        n = len(self.population)
        q = int(self.P * n)
        q = max(2, min(q, n - 2))       # sisakan ruang untuk female + small male
        female_idx = q
        big   = list(range(q))
        small = list(range(q + 1, n))
        return big, female_idx, small

    # ==============================================================
    # OPERATOR DISKRIT: SELISIH DUA SOLUSI
    # ==============================================================

    @staticmethod
    def _diff_cells(a: RosterSolution, b: RosterSolution) -> List[Tuple[str, int]]:
        """
        Sel (personel, hari) yang nilainya berbeda antara solusi a dan b.

        Ini adalah padanan diskrit dari vektor selisih (k_j - k_i) pada
        rumus gerakan KMA asli. Hari terkunci diabaikan karena tidak
        pernah boleh berubah.
        """
        cells = []
        for p in a.personnel:
            sch_a, sch_b = a.roster[p.id], b.roster[p.id]
            for d in range(a.days):
                if sch_a[d] != sch_b[d] and not a.is_locked(p.id, d):
                    cells.append((p.id, d))
        return cells

    def _apply_cells(self, target: RosterSolution, source: RosterSolution,
                     cells: List[Tuple[str, int]]) -> RosterSolution:
        """Salin nilai sel terpilih dari source ke target (gerakan mendekat)."""
        pmap = {p.id: p for p in target.personnel}
        protected = compute_protected_days(target)

        for pid, d in cells:
            if target.is_locked(pid, d) or d in protected.get(pid, set()):
                continue
            val = source.roster[pid][d]
            if val in NON_WORK:
                target.roster[pid][d] = OFF
                continue
            if safe_to_assign(target, pmap[pid], d, val):
                target.roster[pid][d] = val
        return target

    def _randomize_cells(self, target: RosterSolution,
                         cells: List[Tuple[str, int]]) -> RosterSolution:
        """Acak sel terpilih ke nilai valid lain (gerakan menjauh / distraction)."""
        pmap = {p.id: p for p in target.personnel}
        protected = compute_protected_days(target)

        for pid, d in cells:
            if target.is_locked(pid, d) or d in protected.get(pid, set()):
                continue
            p = pmap[pid]
            allowed = self.allowed_shifts_at(target, p, d)
            if not allowed:
                target.roster[pid][d] = OFF
                continue
            chosen = random.choice(allowed + [OFF])
            if chosen not in NON_WORK and not safe_to_assign(target, p, d, chosen):
                chosen = OFF
            target.roster[pid][d] = chosen
        return target

    # ==============================================================
    # GERAKAN 1: BIG MALES - HILE
    # ==============================================================

    def _move_big_male(self, i: int, big: List[int]) -> RosterSolution:
        """
        Gerakan big male ke-i terhadap seluruh big male lain (Eq. 3-4).

        Aturan paper: bila big male lain LEBIH BAIK, tertarik padanya
        (eksploitasi). Bila lebih buruk, tertarik hanya dengan probabilitas
        0.5, selain itu menjauh (eksplorasi). Skema ini menjamin peluang
        eksploitasi selalu lebih besar daripada eksplorasi.
        """
        moved = self.population[i].clone()

        for j in big:
            if j == i:
                continue

            other = self.population[j]
            cells = self._diff_cells(moved, other)
            if not cells:
                continue

            # r1 pada rumus asli: proporsi acak dari selisih yang diterapkan
            r1 = random.random()
            k  = max(1, int(len(cells) * r1))
            picked = random.sample(cells, min(k, len(cells)))

            j_better = self.pop_scores[j] < self.pop_scores[i]
            if j_better or random.random() < 0.5:
                moved = self._apply_cells(moved, other, picked)     # attraction
            else:
                moved = self._randomize_cells(moved, picked)        # distraction

        return full_repair(moved, self.C)

    # ==============================================================
    # GERAKAN 2: FEMALE - MIME
    # ==============================================================

    def _mate(self, female: RosterSolution,
              winner: RosterSolution) -> List[RosterSolution]:
        """
        Reproduksi seksual dengan big male terbaik (Eq. 5).

        Rumus asli menghasilkan dua offspring yang saling komplementer
        lewat kombinasi r dan (1-r). Padanan diskritnya: sel berbeda dibagi
        dua secara acak; offspring pertama mengambil satu bagian dari
        pemenang, offspring kedua mengambil bagian sisanya.
        """
        cells = self._diff_cells(female, winner)
        if not cells:
            return [female.clone()]

        random.shuffle(cells)
        cut = int(len(cells) * random.random())
        part_a, part_b = cells[:cut], cells[cut:]

        child1 = self._apply_cells(female.clone(), winner, part_a)
        child2 = self._apply_cells(female.clone(), winner, part_b)

        return [full_repair(child1, self.C), full_repair(child2, self.C)]

    def _parthenogenesis(self, female: RosterSolution) -> RosterSolution:
        """
        Reproduksi aseksual (Eq. 7): mutasi mandiri dalam radius kecil.

        Pada paper radius alpha=0.1 berarti solusi baru dibangkitkan dalam
        10% rentang ruang pencarian. Padanan diskritnya: mengubah 10% sel
        yang boleh diubah ke nilai valid lain.
        """
        return self.mutate(female, rate=self.PARTHENO_RADIUS)

    def _move_female(self, female_idx: int) -> RosterSolution:
        """Female memilih kawin atau partenogenesis dengan probabilitas 0.5."""
        female = self.population[female_idx]

        if random.random() < 0.5:
            offspring = self._mate(female, self.population[0])
        else:
            offspring = [self._parthenogenesis(female)]

        # Female diperbarui hanya bila offspring lebih baik dari dirinya
        best_sol = female
        best_sc  = self.pop_scores[female_idx]
        for child in offspring:
            sc, _, _ = self.score(child)
            if sc < best_sc:
                best_sol, best_sc = child, sc
        return best_sol

    # ==============================================================
    # GERAKAN 3: SMALL MALES - LIHE (MLIPIR)
    # ==============================================================

    def _mlipir(self, i: int, big: List[int]) -> RosterSolution:
        """
        Gerakan mlipir small male ke-i (Eq. 8-9).

        Small male mengikuti big male hanya pada SEBAGIAN dimensi, dipilih
        dengan probabilitas mlipir rate d. Inilah inti LIHE: karena hanya
        sebagian dimensi yang diikuti, small male tidak pernah benar-benar
        menyamai big male sehingga tetap menjelajah ruang di sekitarnya,
        namun tetap membawa sedikit informasi dari solusi berkualitas.
        """
        moved = self.population[i].clone()

        for j in big:
            other = self.population[j]
            cells = self._diff_cells(moved, other)
            if not cells:
                continue

            # r2 < d pada rumus asli: seleksi dimensi berdasar mlipir rate
            picked = [c for c in cells if random.random() < self.D]
            if not picked:
                continue

            # r1: kecepatan gerakan, proporsi acak dari dimensi terpilih
            r1 = random.random()
            k  = max(1, int(len(picked) * r1))
            moved = self._apply_cells(moved, other, random.sample(picked, min(k, len(picked))))

        return full_repair(moved, self.C)

    # ==============================================================
    # ADAPTASI POPULASI (Eq. 10)
    # ==============================================================

    def _adapt_population(self, personnel, days, category):
        """
        Perbesar populasi saat stagnan, perkecil saat membaik.

        Paper: bila dua perbaikan fitness berturut-turut positif, kurangi
        populasi (fokus eksploitasi). Bila dua-duanya nol (stagnan), tambah
        populasi (dorong eksplorasi untuk keluar dari optimum lokal).
        """
        if not self.adapt_pop or len(self._fit_trace) < 3:
            return

        f1, f2, f3 = self._fit_trace[-3:]
        d1 = abs(f1 - f2) / f1 if f1 else 0.0
        d2 = abs(f2 - f3) / f2 if f2 else 0.0

        if d1 > 0 and d2 > 0 and len(self.population) - self.POP_STEP >= self.POP_MIN:
            # membaik: buang individu terburuk
            for _ in range(self.POP_STEP):
                self.population.pop()
                self.pop_scores.pop()
                self.pop_fits.pop()

        elif d1 == 0 and d2 == 0 and len(self.population) + self.POP_STEP <= self.POP_MAX:
            # stagnan: tambah individu baru dari mutasi solusi terbaik
            for _ in range(self.POP_STEP):
                fresh = self.mutate(self.population[0], rate=0.25)
                sc, fit, _ = self.score(fresh)
                self.population.append(fresh)
                self.pop_scores.append(sc)
                self.pop_fits.append(fit)
            self._sort_pop()

    # ==============================================================
    # MAIN LOOP
    # ==============================================================

    def optimize(self, personnel: List[ATCPersonnel], days: int,
                 category: str, progress_callback=None
                 ) -> Tuple[RosterSolution, List[float]]:

        t_start = time.time()
        self._prepare(personnel, days, category)

        sep = '=' * 68
        print("\n%s" % sep)
        print("  KOMODO MLIPIR ALGORITHM - ATC Rostering")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Kategori: %s"
              % (len(personnel), days, category.upper()))
        print("  POP=%d  p=%.2f (big male)  d=%.2f (mlipir rate)  Iterasi=%d"
              % (self.POP, self.P, self.D, self.NI))
        print("%s\n" % sep)

        # --- inisialisasi ------------------------------------------
        print("[KMA] Inisialisasi populasi Komodo...")
        self.population = [
            self.random_solution(personnel, days, category, seed=i * 7 + 1)
            for i in range(self.POP)
        ]
        self._evaluate_pop()

        best_sol = self.population[0].clone()
        best_sc  = self.pop_scores[0]
        best_fit = self.pop_fits[0]
        self._fit_trace = [best_fit]

        big, female_idx, small = self._split_groups()
        print("[KMA]   Kelompok: %d big male, 1 female, %d small male"
              % (len(big), len(small)))
        print("[KMA]   Terbaik : fitness=%.4f  hard=%d  soft=%d"
              % (best_fit, best_sc[0], best_sc[1]))

        self._record(0, best_fit, best_sc, 'init')

        print("[KMA] Evolusi (%d iterasi)..." % self.NI)
        print("[KMA] %5s | %8s | %6s | %6s | %5s | %s"
              % ('Iter', 'Fitness', 'Hard', 'Soft', 'Pop', 'Catatan'))

        for it in range(self.NI):
            big, female_idx, small = self._split_groups()

            # --- 1. Big males: HILE ------------------------------
            new_big = []
            for i in big:
                cand = self._move_big_male(i, big)
                sc, fit, _ = self.score(cand)
                # paper: pertahankan posisi terbaik antara lama dan baru
                if sc < self.pop_scores[i]:
                    new_big.append((i, cand, sc, fit))

            for i, cand, sc, fit in new_big:
                self.population[i] = cand
                self.pop_scores[i] = sc
                self.pop_fits[i]   = fit

            # --- 2. Female: MIME ---------------------------------
            fem = self._move_female(female_idx)
            sc, fit, _ = self.score(fem)
            self.population[female_idx] = fem
            self.pop_scores[female_idx] = sc
            self.pop_fits[female_idx]   = fit

            # --- 3. Small males: LIHE (mlipir) -------------------
            # Paper: posisi baru small male SELALU dipertahankan tanpa
            # survivor selection, karena big male sudah menjamin elitisme.
            for i in small:
                cand = self._mlipir(i, big)
                sc, fit, _ = self.score(cand)
                self.population[i] = cand
                self.pop_scores[i] = sc
                self.pop_fits[i]   = fit

            self._sort_pop()

            note = ''
            if self.pop_scores[0] < best_sc:
                best_sol = self.population[0].clone()
                best_sc  = self.pop_scores[0]
                best_fit = self.pop_fits[0]
                self.converged_at = it + 1
                note = '*'

            self._fit_trace.append(best_fit)
            self._adapt_population(personnel, days, category)

            self._record(it + 1, best_fit, best_sc, note)
            self._emit(progress_callback, it + 1, best_fit, best_sc)

            if note or it % 25 == 0:
                print("[KMA] %5d | %8.4f | %6d | %6d | %5d | %s"
                      % (it + 1, best_fit, best_sc[0], best_sc[1],
                         len(self.population), note))

            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[KMA] * Zero hard violation & target fitness tercapai "
                      "pada iterasi %d" % (it + 1))
                break

        self.elapsed = time.time() - t_start

        _, final_viol = self.eval.evaluate(best_sol)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR - KMA")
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
