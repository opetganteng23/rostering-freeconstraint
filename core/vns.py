"""
Variable Neighborhood Search (VNS) untuk rostering ATC.

Mladenovic & Hansen (1997). Variable neighborhood search.
Computers & Operations Research, 24(11), 1097-1100.

PRINSIP DASAR
-------------
VNS berangkat dari tiga pengamatan:

  1. Optimum lokal pada satu struktur ketetanggaan belum tentu optimum
     lokal pada struktur ketetanggaan lain.
  2. Optimum global adalah optimum lokal pada SEMUA struktur ketetanggaan.
  3. Optimum lokal berbagai struktur umumnya berdekatan satu sama lain.

Karena itu VNS memakai BEBERAPA struktur ketetanggaan N_1, ..., N_kmax
yang membesar secara bertahap, lalu berpindah-pindah di antaranya begitu
pencarian mandek.

SIKLUS VNS
----------
    Step 1  Bangkitkan solusi awal
    Step 2  k <- 1
    Step 3  Shaking   : ambil solusi acak S' dari ketetanggaan N_k(S)
    Step 4  Local search: perbaiki S' menjadi optimum lokal S''
    Step 5  Move or not:
              bila S'' lebih baik  -> S <- S'', k <- 1   (kembali ke awal)
              bila tidak           -> k <- k + 1         (perbesar radius)
    Step 6  Ulangi Step 3 hingga k > kmax, lalu reset k <- 1

PERAN DALAM PENELITIAN
----------------------
VNS melengkapi dua pasangan ablation yang sudah ada:

    HSA vs HSA-plus  -> kontribusi mekanisme penguatan
    GA  vs NSGA-II   -> kontribusi seleksi multi-objective
    VNS vs lainnya   -> kontribusi pencarian berbasis TRAJEKTORI

VNS adalah satu-satunya algoritma berbasis trajektori (single-solution)
di antara pembanding; HSA, GA, NSGA-II, dan KMA semuanya berbasis
populasi. Perbandingan ini menjawab: apakah memelihara sekumpulan solusi
memang perlu, atau menelusuri satu solusi secara sistematis sudah cukup?

STRUKTUR KETETANGGAAN
---------------------
Empat struktur dipakai, diurutkan dari yang paling lokal ke paling luas:

    N_1  Ganti shift        - ubah penugasan pada beberapa sel
    N_2  Tukar antarhari    - tukar dua hari milik personel yang sama
    N_3  Tukar antarpersonel- tukar jadwal satu hari antara dua personel
    N_4  Acak blok          - acak ulang satu blok hari berturut-turut

Radius tiap struktur juga membesar seiring k, sehingga guncangan makin
kuat ketika pencarian makin lama mandek.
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


class VNSOptimizer(BaseOptimizer):

    name  = 'VNS'
    label = 'Variable Neighborhood Search'

    def __init__(self,
                 ni:            int   = 400,
                 k_max:         int   = 4,
                 local_rounds:  int   = 2,
                 local_moves:   int   = 60,
                 shake_base:    float = 0.05,
                 n_restart:     int   = 5,
                 **kwargs):
        super().__init__(ni=ni, **kwargs)

        self.KMAX         = max(1, k_max)
        self.local_rounds = local_rounds
        self.local_moves  = local_moves
        self.shake_base   = shake_base
        self.n_restart    = n_restart

        # statistik pemakaian tiap struktur ketetanggaan, untuk dilaporkan
        self.neighborhood_hits: Dict[int, int] = {}

    # ==============================================================
    # STEP 3: SHAKING - ambil solusi acak dari ketetanggaan N_k
    # ==============================================================

    def _shake(self, sol: RosterSolution, k: int) -> RosterSolution:
        """
        Guncang solusi memakai struktur ketetanggaan ke-k.

        Struktur dipilih berdasarkan k, dan radiusnya membesar seiring k
        sehingga guncangan makin kuat ketika pencarian makin lama mandek.
        """
        kind = (k - 1) % 4
        intensity = self.shake_base * k        # radius tumbuh dengan k

        if kind == 0:
            return self._nb_change_shift(sol, intensity)
        if kind == 1:
            return self._nb_swap_days(sol, k)
        if kind == 2:
            return self._nb_swap_personnel(sol, k)
        return self._nb_randomize_block(sol, k)

    # ---- N_1: ganti shift -------------------------------------
    def _nb_change_shift(self, sol: RosterSolution,
                         rate: float) -> RosterSolution:
        """Ubah penugasan pada sebagian sel ke shift valid lain."""
        return self.mutate(sol, rate=min(0.5, rate))

    # ---- N_2: tukar antarhari ---------------------------------
    def _nb_swap_days(self, sol: RosterSolution, k: int) -> RosterSolution:
        """
        Tukar penugasan dua hari milik personel yang sama.

        Berbeda dari mengganti shift, operasi ini MEMPERTAHANKAN komposisi
        beban kerja personel tersebut - hanya urutannya yang berubah.
        Berguna untuk memperbaiki pola istirahat tanpa mengubah total jam.
        """
        out = sol.clone()
        protected = compute_protected_days(out)
        n_swap = max(1, k * 2)

        for p in out.personnel:
            for _ in range(n_swap):
                d1 = random.randrange(out.days)
                d2 = random.randrange(out.days)
                if d1 == d2:
                    continue
                if out.is_locked(p.id, d1) or out.is_locked(p.id, d2):
                    continue
                if d1 in protected.get(p.id, set()) or d2 in protected.get(p.id, set()):
                    continue

                sch = out.roster[p.id]
                sch[d1], sch[d2] = sch[d2], sch[d1]

        return full_repair(out, self.C)

    # ---- N_3: tukar antarpersonel -----------------------------
    def _nb_swap_personnel(self, sol: RosterSolution, k: int) -> RosterSolution:
        """
        Tukar penugasan satu hari antara dua personel di sektor yang sama.

        Operasi ini MEMPERTAHANKAN jumlah orang per shift pada hari itu,
        sehingga tidak pernah merusak pemenuhan staffing - hanya
        memindahkan beban antarpersonel. Berguna untuk pemerataan.
        """
        out = sol.clone()
        protected = compute_protected_days(out)

        # kelompokkan per sektor agar pertukaran tetap sah
        by_sector: Dict[str, List[ATCPersonnel]] = {}
        for p in out.personnel:
            by_sector.setdefault(p.sector, []).append(p)

        n_swap = max(1, k * 3)

        for members in by_sector.values():
            if len(members) < 2:
                continue
            for _ in range(n_swap):
                pa, pb = random.sample(members, 2)
                d = random.randrange(out.days)

                if out.is_locked(pa.id, d) or out.is_locked(pb.id, d):
                    continue
                if d in protected.get(pa.id, set()) or d in protected.get(pb.id, set()):
                    continue

                va = out.roster[pa.id][d]
                vb = out.roster[pb.id][d]
                if va == vb:
                    continue

                # tukar hanya bila kedua arah tetap aman
                ok_a = vb in NON_WORK or safe_to_assign(out, pa, d, vb)
                ok_b = va in NON_WORK or safe_to_assign(out, pb, d, va)
                if ok_a and ok_b:
                    out.roster[pa.id][d] = vb
                    out.roster[pb.id][d] = va

        return full_repair(out, self.C)

    # ---- N_4: acak blok ---------------------------------------
    def _nb_randomize_block(self, sol: RosterSolution, k: int) -> RosterSolution:
        """
        Acak ulang satu blok hari berturut-turut pada sebagian personel.

        Ini guncangan paling kuat: seluruh pola dalam blok dibuang dan
        dibangun ulang. Dipakai ketika struktur yang lebih lokal sudah
        tidak mampu melepaskan pencarian dari optimum lokal.
        """
        out = sol.clone()
        protected = compute_protected_days(out)
        block = min(out.days, max(2, k * 2))

        # hanya sebagian personel yang diguncang, agar tidak kehilangan
        # seluruh struktur solusi sekaligus
        victims = random.sample(list(out.personnel),
                                max(1, len(out.personnel) // 4))

        for p in victims:
            start = random.randrange(max(1, out.days - block + 1))
            for d in range(start, min(out.days, start + block)):
                if out.is_locked(p.id, d) or d in protected.get(p.id, set()):
                    continue
                allowed = self.allowed_shifts_at(out, p, d)
                if not allowed:
                    out.roster[p.id][d] = OFF
                    continue
                choice = random.choice(allowed + [OFF])
                if choice not in NON_WORK and not safe_to_assign(out, p, d, choice):
                    choice = OFF
                out.roster[p.id][d] = choice

        return full_repair(out, self.C)

    # ==============================================================
    # STEP 4: LOCAL SEARCH
    # ==============================================================

    def _local_search(self, sol: RosterSolution) -> Tuple[RosterSolution, Tuple, float]:
        """
        Hill climbing terarah pada sel yang benar-benar melanggar.

        Perbaikan dinilai IN-PLACE: satu sel diubah, skor dihitung, dan
        perubahan dikembalikan bila tidak membaik. Cara ini menghindari
        clone plus full_repair untuk setiap kandidat, yang akan membuat
        biaya membengkak ribuan kali lipat.
        """
        best = sol.clone()
        best_sc, best_fit, viol = self.score(best)

        for _ in range(self.local_rounds):
            improved = False

            # Fokus pada personel yang tercatat melanggar
            offenders = []
            for key, n in viol.items():
                if '_' in key:
                    pid = key.rsplit('_', 1)[0]
                    if pid not in offenders:
                        offenders.append(pid)

            pmap = {p.id: p for p in best.personnel}
            protected = compute_protected_days(best)
            moves = 0

            for pid in offenders:
                p = pmap.get(pid)
                if p is None:
                    continue

                for d in range(best.days):
                    if moves >= self.local_moves:
                        break
                    if best.is_locked(pid, d) or d in protected.get(pid, set()):
                        continue

                    original = best.roster[pid][d]
                    options = self.allowed_shifts_at(best, p, d) + [OFF]

                    for opt in options:
                        if opt == original:
                            continue
                        if opt not in NON_WORK and not safe_to_assign(best, p, d, opt):
                            continue

                        best.roster[pid][d] = opt
                        sc, fit, v = self.score(best)
                        moves += 1

                        if sc < best_sc:
                            best_sc, best_fit, viol = sc, fit, v
                            improved = True
                            break                      # terima perubahan
                        best.roster[pid][d] = original  # kembalikan

                if moves >= self.local_moves:
                    break

            if not improved:
                break

        # Satu kali repair di akhir ronde, bukan per kandidat
        repaired = full_repair(best, self.C)
        sc_r, fit_r, _ = self.score(repaired)
        if sc_r <= best_sc:
            return repaired, sc_r, fit_r
        return best, best_sc, best_fit

    # ==============================================================
    # MAIN LOOP
    # ==============================================================

    def optimize(self, personnel: List[ATCPersonnel], days: int,
                 category: str, progress_callback=None
                 ) -> Tuple[RosterSolution, List[float]]:

        t_start = time.time()
        self._prepare(personnel, days, category)
        self.neighborhood_hits = {k: 0 for k in range(1, self.KMAX + 1)}

        sep = '=' * 68
        print("\n%s" % sep)
        print("  VARIABLE NEIGHBORHOOD SEARCH - ATC Rostering")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Kategori: %s"
              % (len(personnel), days, category.upper()))
        print("  kmax=%d  local_rounds=%d  shake_base=%.2f  Iterasi=%d"
              % (self.KMAX, self.local_rounds, self.shake_base, self.NI))
        print("  Struktur: N1 ganti shift, N2 tukar hari, "
              "N3 tukar personel, N4 acak blok")
        print("%s\n" % sep)

        # --- Step 1: solusi awal ----------------------------------
        print("[VNS] Step 1: Solusi awal...")
        best = self.random_solution(personnel, days, category, seed=1)
        best, best_sc, best_fit = self._local_search(best)
        print("[VNS]   Terbaik : fitness=%.4f  hard=%d  soft=%d"
              % (best_fit, best_sc[0], best_sc[1]))

        self._record(0, best_fit, best_sc, 'init')

        print("[VNS] Step 2-6: Pencarian (%d iterasi)..." % self.NI)
        print("[VNS] %5s | %3s | %8s | %6s | %6s | %s"
              % ('Iter', 'k', 'Fitness', 'Hard', 'Soft', 'Catatan'))

        k = 1
        stagnant = 0

        for it in range(self.NI):
            note = ''

            # --- Step 3: shaking ----------------------------------
            candidate = self._shake(best, k)

            # --- Step 4: local search -----------------------------
            candidate, cand_sc, cand_fit = self._local_search(candidate)

            # --- Step 5: move or not ------------------------------
            if cand_sc < best_sc:
                best, best_sc, best_fit = candidate, cand_sc, cand_fit
                self.neighborhood_hits[k] = self.neighborhood_hits.get(k, 0) + 1
                self.converged_at = it + 1
                note = '*'
                k = 1                    # kembali ke ketetanggaan terkecil
                stagnant = 0
            else:
                k += 1                   # perbesar radius
                stagnant += 1
                if k > self.KMAX:
                    k = 1
                    note = 'siklus'

            # --- restart adaptif ----------------------------------
            # Bila seluruh struktur sudah dicoba berkali-kali tanpa hasil,
            # mulai dari solusi baru sambil tetap menyimpan yang terbaik.
            if self.n_restart and stagnant >= self.KMAX * self.n_restart:
                fresh = self.random_solution(personnel, days, category,
                                             seed=random.randint(1, 10 ** 6))
                fresh, f_sc, f_fit = self._local_search(fresh)
                if f_sc < best_sc:
                    best, best_sc, best_fit = fresh, f_sc, f_fit
                    self.converged_at = it + 1
                    note = 'RESTART*'
                else:
                    note = 'restart'
                k = 1
                stagnant = 0

            self._record(it + 1, best_fit, best_sc, note)
            self._emit(progress_callback, it + 1, best_fit, best_sc)

            if note or it % 25 == 0:
                print("[VNS] %5d | %3d | %8.4f | %6d | %6d | %s"
                      % (it + 1, k, best_fit, best_sc[0], best_sc[1], note))

            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[VNS] * Zero hard violation & target fitness tercapai "
                      "pada iterasi %d" % (it + 1))
                break

        self.elapsed = time.time() - t_start

        _, final_viol = self.eval.evaluate(best)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR - VNS")
        print("  %s" % ('-' * 64))
        print("  Fitness            : %.4f (%.1f%%)" % (best_fit, best_fit * 100))
        print("  Hard violations    : %d" % best_sc[0])
        print("  Soft violations    : %d" % best_sc[1])
        print("  Waktu              : %.1f detik" % self.elapsed)
        print("  %s" % ('-' * 64))
        print("  Perbaikan per struktur ketetanggaan:")
        names = {1: 'N1 ganti shift', 2: 'N2 tukar hari',
                 3: 'N3 tukar personel', 4: 'N4 acak blok'}
        for kk in sorted(self.neighborhood_hits):
            print("    %-20s : %d kali"
                  % (names.get(kk, 'N%d' % kk), self.neighborhood_hits[kk]))
        print("  %s" % ('-' * 64))
        for k_ in self.eval.HARD_KEYS:
            print("  [Hard] %-18s : %d" % (k_, vs.get(k_, 0)))
        for k_ in self.eval.SOFT_KEYS:
            print("  [Soft] %-18s : %d" % (k_, vs.get(k_, 0)))
        print("%s\n" % sep)

        return best, self.convergence_history

    def vns_stats(self) -> Dict:
        """Statistik pemakaian struktur ketetanggaan, untuk laporan."""
        total = sum(self.neighborhood_hits.values())
        return {
            'neighborhood_hits': dict(self.neighborhood_hits),
            'total_improvements': total,
            'k_max': self.KMAX,
        }
