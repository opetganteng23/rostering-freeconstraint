"""
Harmony Search Algorithm (HSA) MURNI untuk rostering shift kerja.

Geem, Kim & Loganathan (2001). A New Heuristic Optimization Algorithm:
Harmony Search. Simulation, 76(2), 60-68.

TUJUAN FILE INI
---------------
Menjadi BASELINE yang jujur untuk perbandingan ilmiah. Implementasi ini
hanya berisi tiga langkah kanonik HSA sesuai paper aslinya:

    Step 1  Inisialisasi Harmony Memory (HM) secara acak
    Step 2  Improvisasi solusi baru lewat tiga mekanisme:
              - memory consideration  (probabilitas HMCR)
              - pitch adjustment      (probabilitas PAR)
              - random selection      (probabilitas 1 - HMCR)
    Step 3  Perbarui HM bila solusi baru lebih baik dari yang terburuk

Tidak ada yang lain. Tidak ada local search, tidak ada polishing akhir,
tidak ada perturbasi, tidak ada restart, tidak ada parameter adaptif,
tidak ada bias pengisian shift.

BEDA DENGAN core/harmony_search.py
----------------------------------
`HarmonySearchOptimizer` adalah HSA yang DIPERKUAT dengan tujuh mekanisme
tambahan (local search, close-to-zero, polish-soft, perturbasi, restart,
HMCR/PAR adaptif, bias shift). Versi itu berguna sebagai sistem produksi,
tetapi TIDAK layak dipakai sebagai baseline pembanding: bila HSA-plus
mengalahkannya, kita tidak tahu apakah kemenangan berasal dari penguatan
atau dari tujuh mekanisme tersebut.

Kelas di file ini menghapus semuanya, sehingga HSA murni tetap menjadi
baseline yang bersih untuk perbandingan.

MENGAPA full_repair TETAP DIPAKAI
---------------------------------
`full_repair` di sini BUKAN penguatan algoritma, melainkan penjaga
validitas REPRESENTASI. Perannya memastikan hari cuti/izin/diklat/sakit
yang diinput pengguna tidak pernah ditimpa, dan penugasan yang mustahil
secara fisik tidak muncul.

Fungsi ini dipakai SERAGAM oleh seluruh algoritma pembanding (GA, NSGA-II,
KMA, VNS) lewat `BaseOptimizer.mutate()` dan `random_solution()`.
Karena berlaku sama untuk semua, ia tidak memberi keunggulan pada
algoritma mana pun - persis seperti fungsi evaluasi yang juga dibuat
identik untuk semua. Yang dibandingkan tetap murni strategi pencarian.
"""

import random
import time
from typing import List, Tuple, Dict

from .base import BaseOptimizer, _gap_ok
from .constraints import (
    Personnel, RosterSolution,
    NON_WORK, OFF, LOCKED_CODES,
    full_repair, compute_protected_days, safe_to_assign,
)


class PureHarmonySearchOptimizer(BaseOptimizer):

    name  = 'HSA'
    label = 'Harmony Search Algorithm (murni)'

    def __init__(self,
                 hms:  int   = 20,
                 hmcr: float = 0.90,
                 par:  float = 0.35,
                 bw:   float = 0.30,
                 ni:   int   = 400,
                 **kwargs):
        super().__init__(ni=ni, **kwargs)

        self.HMS  = hms
        self.HMCR = hmcr      # Harmony Memory Considering Rate - TETAP
        self.PAR  = par       # Pitch Adjusting Rate            - TETAP
        self.BW   = bw        # Bandwidth                       - TETAP

        self.harmony_memory: List[RosterSolution] = []
        self.fitness_memory: List[float]          = []
        self.score_memory:   List[Tuple]          = []

    # ==============================================================
    # STEP 1: INISIALISASI HARMONY MEMORY
    # ==============================================================

    def _hm_init(self, personnel, days, category):
        """
        Isi HM dengan HMS solusi acak.

        Berbeda dengan versi diperkuat, TIDAK ada local search awal di sini.
        HM benar-benar berisi solusi acak apa adanya.
        """
        self.harmony_memory = []
        self.fitness_memory = []
        self.score_memory   = []

        for i in range(self.HMS):
            sol = self.random_solution(personnel, days, category, seed=i * 7 + 1)
            sc, fit, _ = self.score(sol)
            self.harmony_memory.append(sol)
            self.fitness_memory.append(fit)
            self.score_memory.append(sc)

        self._hm_sort()

    def _hm_sort(self):
        """Urutkan HM dari terbaik ke terburuk berdasarkan skor lexicographic."""
        order = sorted(range(len(self.score_memory)),
                       key=lambda i: self.score_memory[i])
        self.harmony_memory = [self.harmony_memory[i] for i in order]
        self.fitness_memory = [self.fitness_memory[i] for i in order]
        self.score_memory   = [self.score_memory[i]   for i in order]

    # ==============================================================
    # STEP 2: IMPROVISASI
    # ==============================================================

    def _pick_reference(self) -> RosterSolution:
        """
        Pilih harmoni yang menjadi kerangka awal improvisasi.

        HSA murni memilih anggota Harmony Memory secara acak seragam.
        Metode ini dipisahkan agar subclass dapat mengganti
        cara pemilihannya tanpa menyentuh logika improvisasi, sehingga
        tiga mekanisme kanonik HSA dijamin identik di kedua algoritma.
        """
        return random.choice(self.harmony_memory)

    def _improvise(self) -> RosterSolution:
        """
        Bangkitkan satu harmoni baru memakai tiga mekanisme kanonik HSA.

        Perhatikan bahwa improvisasi memakai SELURUH isi Harmony Memory
        sebagai sumber nilai (bukan solusi terbaik saja), persis seperti
        rumusan asli pada Persamaan 2.4 proposal.
        """
        return self._improvise_from(self._pick_reference())

    def _improvise_from(self, base: RosterSolution) -> RosterSolution:
        """Improvisasi dengan kerangka awal yang diberikan."""
        new_sol = base.clone()

        shifts    = new_sol.shifts()
        min_g     = self.C.min_rest_between_shifts
        protected = compute_protected_days(base)

        for p in new_sol.personnel:
            pid  = p.id
            days = new_sol.days

            for d in range(days):
                # Hari terkunci milik pengguna tidak pernah disentuh.
                # Ini batasan representasi, bukan penguatan algoritma.
                if new_sol.is_locked(pid, d):
                    continue
                if d in protected.get(pid, set()):
                    new_sol.roster[pid][d] = OFF
                    continue

                prev_sid = new_sol.roster[pid][d - 1] if d > 0 else OFF
                next_sid = new_sol.roster[pid][d + 1] if d + 1 < days else OFF

                allowed = [s.id for s in shifts
                           if new_sol.allowed_after(prev_sid, s.id, min_g)]
                if next_sid not in NON_WORK:
                    nxt = new_sol.get_shift(next_sid)
                    if nxt:
                        allowed = [sid for sid in allowed
                                   if _gap_ok(new_sol, sid, nxt, min_g)]
                if not allowed:
                    new_sol.roster[pid][d] = OFF
                    continue

                valid = allowed + [OFF]

                if random.random() < self.HMCR:
                    # --- Mekanisme 1: memory consideration -------------
                    # Ambil nilai dari salah satu harmoni di HM.
                    mem = random.choice(self.harmony_memory)
                    val = mem.roster[pid][d]
                    if val in LOCKED_CODES:
                        val = OFF
                    if val not in NON_WORK and val not in allowed:
                        val = random.choice(valid)

                    # --- Mekanisme 2: pitch adjustment -----------------
                    if random.random() < self.PAR:
                        val = self._pitch(val, allowed)

                    chosen = val
                else:
                    # --- Mekanisme 3: random selection -----------------
                    # Pemilihan acak seragam, TANPA bias ke shift yang
                    # sedang kekurangan orang.
                    chosen = random.choice(valid)

                if chosen not in NON_WORK and not safe_to_assign(new_sol, p, d, chosen):
                    chosen = OFF

                new_sol.roster[pid][d] = chosen

        return full_repair(new_sol, self.C)

    def _pitch(self, current: str, allowed: List[str]) -> str:
        """
        Pitch adjustment: geser nilai ke tetangga terdekat.

        Pada HSA bilangan real, penyesuaian berupa x +/- rand()*BW. Untuk
        ruang kategorikal, padanannya adalah menggeser satu langkah pada
        daftar shift yang tersedia. Bandwidth BW mengendalikan seberapa
        besar peluang geseran itu terjadi.
        """
        full = [OFF] + allowed
        if current not in full:
            return random.choice(full)
        if random.random() >= self.BW:
            return current
        idx = full.index(current)
        idx = max(0, min(len(full) - 1, idx + random.choice([-1, 1])))
        return full[idx]

    # ==============================================================
    # STEP 3: PERBARUI HARMONY MEMORY
    # ==============================================================

    def _hm_update(self, sol: RosterSolution, fit: float, sc: Tuple) -> bool:
        """
        Ganti harmoni TERBURUK bila solusi baru lebih baik.

        Inilah satu-satunya mekanisme seleksi pada HSA murni. Tidak ada
        re-injeksi elit, tidak ada restart.
        """
        if sc < self.score_memory[-1]:
            self.harmony_memory[-1] = sol.clone()
            self.fitness_memory[-1] = fit
            self.score_memory[-1]   = sc
            self._hm_sort()
            return True
        return False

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
        print("  HARMONY SEARCH ALGORITHM (MURNI) - AILO Rostering")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Profil: %s"
              % (len(personnel), days, category.upper()))
        print("  HMS=%d  HMCR=%.2f  PAR=%.2f  BW=%.2f  NI=%d"
              % (self.HMS, self.HMCR, self.PAR, self.BW, self.NI))
        print("  Tanpa: local search, polishing, perturbasi, restart, "
              "parameter adaptif")
        print("%s\n" % sep)

        # --- Step 1 ------------------------------------------------
        print("[HSA] Step 1: Inisialisasi Harmony Memory...")
        self._hm_init(personnel, days, category)

        best_sol = self.harmony_memory[0].clone()
        best_fit = self.fitness_memory[0]
        best_sc  = self.score_memory[0]
        print("[HSA]   Terbaik : fitness=%.4f  hard=%d  soft=%d"
              % (best_fit, best_sc[0], best_sc[1]))

        self._record(0, best_fit, best_sc, 'init')

        print("[HSA] Step 2-3: Improvisasi (%d iterasi)..." % self.NI)
        print("[HSA] %5s | %8s | %6s | %6s | %s"
              % ('Iter', 'Fitness', 'Hard', 'Soft', 'Catatan'))

        for it in range(self.NI):
            # --- Step 2: improvisasi -------------------------------
            new_sol = self._improvise()
            sc, fit, _ = self.score(new_sol)

            # --- Step 3: perbarui HM -------------------------------
            self._hm_update(new_sol, fit, sc)

            note = ''
            if sc < best_sc:
                best_sol, best_fit, best_sc = new_sol.clone(), fit, sc
                self.converged_at = it + 1
                note = '*'

            self._record(it + 1, best_fit, best_sc, note)
            self._emit(progress_callback, it + 1, best_fit, best_sc)

            if note or it % 25 == 0:
                print("[HSA] %5d | %8.4f | %6d | %6d | %s"
                      % (it + 1, best_fit, best_sc[0], best_sc[1], note))

            # Kriteria berhenti: solusi sempurna sudah ditemukan.
            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[HSA] * Zero hard violation & target fitness tercapai "
                      "pada iterasi %d" % (it + 1))
                break

        self.elapsed = time.time() - t_start

        _, final_viol = self.eval.evaluate(best_sol)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR - HSA MURNI")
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
