"""
Harmony Search Algorithm (HSA) untuk rostering ATC.

Geem, Kim & Loganathan (2001). A New Heuristic Optimization Algorithm:
Harmony Search. Simulation, 76(2), 60-68.

Penguatan dibanding HSA polos, dirancang untuk menekan pelanggaran
hard constraint hingga nol:

  1. Multi-start harmony memory  - HM diisi dari beberapa seed berbeda
  2. Adaptive HMCR / PAR         - eksplorasi -> eksploitasi
  3. Lexicographic acceptance    - hard constraint SELALU diprioritaskan
                                   di atas soft constraint dan fitness
  4. Targeted repair pass        - slot pelanggar diperbaiki spesifik
  5. Local search (hill climb)   - perbaikan tetangga pada solusi terbaik
  6. Restart adaptif             - HM diacak ulang bila stagnan panjang
  7. Elitism + re-injection      - solusi terbaik tidak pernah hilang
"""

import numpy as np
import random
from typing import List, Tuple, Dict, Any

from .constraints import (
    ATCConstraints, ATCPersonnel, RosterSolution, Shift,
    NON_WORK, OFF, LEAVE, PERMIT, TRAINING, SICK, LOCKED_CODES,
    ConstraintEvaluator, build_shifts,
    generate_initial_roster, full_repair,
    compute_protected_days, safe_to_assign, _day_counts, is_weekend,
)


class HarmonySearchOptimizer:

    # Identitas untuk tabel perbandingan dan UI
    name  = 'HSA'
    label = 'Harmony Search Algorithm'

    def __init__(self,
                 constraints:       ATCConstraints = None,
                 weights:           Dict[str, float] = None,
                 hms:               int   = 20,
                 hmcr:              float = 0.90,
                 par:               float = 0.35,
                 ni:                int   = 400,
                 hmcr_max:          float = 0.99,
                 par_min:           float = 0.05,
                 bias_needed_shift: float = 0.55,
                 reinject_every:    int   = 40,
                 perturb_every:     int   = 25,
                 perturb_rate:      float = 0.12,
                 local_search_every:int   = 10,
                 restart_after:     int   = 120,
                 target_fitness:    float = 0.999,
                 first_weekday:     int   = 0,
                 shifts:            List[Shift] = None):

        self.C    = constraints or ATCConstraints()
        self.eval = ConstraintEvaluator(self.C, weights, first_weekday)
        self.shifts_override = shifts

        self.HMS      = hms
        self.NI       = ni
        self.bias     = bias_needed_shift
        self.reinject = reinject_every
        self.perturb_every      = perturb_every
        self.perturb_rate       = perturb_rate
        self.local_search_every = local_search_every
        self.restart_after      = restart_after
        self.target_fitness     = target_fitness

        self._hmcr_init = hmcr
        self._par_init  = par
        self._hmcr_max  = hmcr_max
        self._par_min   = par_min

        self.HMCR: float = hmcr
        self.PAR:  float = par

        self.harmony_memory:      List[RosterSolution] = []
        self.fitness_memory:      List[float]          = []
        self.score_memory:        List[Tuple]          = []
        self.convergence_history: List[float]          = []
        self.hard_history:        List[int]            = []
        self.iteration_log:       List[Dict]           = []
        # Metrik pelaporan lintas algoritma
        self.elapsed:      float = 0.0
        self.converged_at: int   = 0
        self.eval_count:   int   = 0

    # ==============================================================
    # SCORING - lexicographic: (hard, soft, -fitness)
    # ==============================================================

    def score(self, sol: RosterSolution) -> Tuple[Tuple[int, int, float], float, Dict[str, int]]:
        """
        Kunci perbandingan solusi. Semakin KECIL semakin baik.
        Hard constraint mendominasi: solusi dengan hard lebih sedikit
        selalu menang, berapa pun nilai soft-nya.
        """
        fit, viol = self.eval.evaluate(sol)
        summary   = self.eval.summarize(viol)
        hard = sum(summary.get(k, 0) for k in self.eval.HARD_KEYS)
        soft = sum(summary.get(k, 0) for k in self.eval.SOFT_KEYS)
        return (hard, soft, -fit), fit, viol

    # ==============================================================
    # HARMONY MEMORY
    # ==============================================================

    def _hm_init(self, personnel, days, category):
        self.harmony_memory = []
        self.fitness_memory = []
        self.score_memory   = []

        for i in range(self.HMS):
            sol = generate_initial_roster(personnel, days, category,
                                          seed=i * 7 + 1, C=self.C,
                                          shifts=self.shifts_override)
            # separuh HM diberi local search awal agar mulai dari titik baik
            if i < max(2, self.HMS // 3):
                sol = self._local_search(sol, rounds=1)
            sc, fit, _ = self.score(sol)
            self.harmony_memory.append(sol)
            self.fitness_memory.append(fit)
            self.score_memory.append(sc)

        self._hm_sort()

    def _hm_sort(self):
        order = sorted(range(len(self.score_memory)),
                       key=lambda i: self.score_memory[i])
        self.harmony_memory = [self.harmony_memory[i] for i in order]
        self.fitness_memory = [self.fitness_memory[i] for i in order]
        self.score_memory   = [self.score_memory[i]   for i in order]

    def _hm_best(self) -> Tuple[RosterSolution, float, Tuple]:
        return (self.harmony_memory[0].clone(),
                self.fitness_memory[0], self.score_memory[0])

    def _hm_update(self, sol: RosterSolution, fit: float, sc: Tuple) -> bool:
        """Ganti anggota terburuk bila solusi baru lebih baik. Elitism dijaga."""
        if sc < self.score_memory[-1]:
            self.harmony_memory[-1] = sol.clone()
            self.fitness_memory[-1] = fit
            self.score_memory[-1]   = sc
            self._hm_sort()
            return True
        return False

    def _hm_reinject(self, sol: RosterSolution, fit: float, sc: Tuple):
        self.harmony_memory[-1] = sol.clone()
        self.fitness_memory[-1] = fit
        self.score_memory[-1]   = sc
        self._hm_sort()

    def _hm_restart(self, personnel, days, category, best_sol, best_fit, best_sc):
        """Bangun ulang sebagian HM (kecuali elit) untuk keluar dari stagnasi."""
        keep = max(1, self.HMS // 4)
        for i in range(keep, self.HMS):
            sol = generate_initial_roster(personnel, days, category,
                                          seed=random.randint(1, 10 ** 6),
                                          C=self.C, shifts=self.shifts_override)
            sc, fit, _ = self.score(sol)
            self.harmony_memory[i] = sol
            self.fitness_memory[i] = fit
            self.score_memory[i]   = sc
        self._hm_reinject(best_sol, best_fit, best_sc)

    # ==============================================================
    # ADAPTIVE PARAMETERS
    # ==============================================================

    def _adapt(self, iteration: int):
        t = iteration / max(self.NI, 1)
        self.HMCR = min(self._hmcr_max,
                        self._hmcr_init + (self._hmcr_max - self._hmcr_init) * t)
        self.PAR  = max(self._par_min,
                        self._par_init - (self._par_init - self._par_min) * t)

    # ==============================================================
    # IMPROVISATION (Step 3)
    # ==============================================================

    def _improvise(self, ref: RosterSolution) -> RosterSolution:
        new_sol   = ref.clone()
        shifts    = ref.shifts()
        min_g     = self.C.min_rest_between_shifts
        protected = compute_protected_days(ref)

        for p in ref.personnel:
            pid  = p.id
            days = ref.days

            for d in range(days):
                # hari terkunci (cuti/izin/diklat/sakit) tidak pernah diubah
                if ref.is_locked(pid, d):
                    continue
                if d in protected.get(pid, set()):
                    new_sol.roster[pid][d] = OFF
                    continue

                prev_sid = new_sol.roster[pid][d - 1] if d > 0 else OFF
                next_sid = new_sol.roster[pid][d + 1] if d + 1 < days else OFF

                allowed = [s.id for s in shifts
                           if new_sol.allowed_after(prev_sid, s.id, min_g)]
                if next_sid not in NON_WORK:
                    nxt = ref.get_shift(next_sid)
                    if nxt:
                        allowed = [sid for sid in allowed
                                   if _gap_ok(ref, sid, nxt, min_g)]
                if not allowed:
                    new_sol.roster[pid][d] = OFF
                    continue

                valid = allowed + [OFF]

                if random.random() < self.HMCR and self.harmony_memory:
                    # -- Memory consideration --------------------------
                    mem = random.choice(self.harmony_memory)
                    val = mem.roster[pid][d]
                    if val in LOCKED_CODES:
                        val = OFF
                    if val not in NON_WORK and val not in allowed:
                        val = random.choice(valid)
                    if random.random() < self.PAR:
                        val = self._pitch(val, allowed)
                    chosen = val
                else:
                    # -- Random selection ------------------------------
                    if len(shifts) > 1 and random.random() < self.bias:
                        chosen = self._most_needed(allowed, new_sol, d, p.sector)
                    else:
                        chosen = random.choice(valid)

                if chosen not in NON_WORK and not safe_to_assign(new_sol, p, d, chosen):
                    chosen = OFF

                new_sol.roster[pid][d] = chosen

        return full_repair(new_sol, self.C)

    def _pitch(self, current: str, allowed: List[str]) -> str:
        full = [OFF] + allowed
        idx  = full.index(current) if current in full else random.randrange(len(full))
        idx  = max(0, min(len(full) - 1, idx + random.choice([-1, 1])))
        return full[idx]

    def _most_needed(self, allowed: List[str], sol: RosterSolution,
                     d: int, sector: str) -> str:
        counts = _day_counts(sol, d, sector)
        return min(allowed, key=lambda s: counts.get(s, 0))

    # ==============================================================
    # LOCAL SEARCH - perbaikan tetangga terarah
    # ==============================================================

    def _local_search(self, sol: RosterSolution, rounds: int = 2,
                      max_moves: int = 400) -> RosterSolution:
        """
        Hill-climbing terarah pada slot yang benar-benar melanggar.

        Efisiensi: skor dihitung IN-PLACE (ubah satu sel, evaluasi, kembalikan
        bila tidak membaik) tanpa clone + full_repair per kandidat. full_repair
        hanya dijalankan sekali di akhir setiap ronde, sehingga biaya turun
        dari ribuan repair menjadi satu.
        """
        best = sol.clone()
        best_sc, _, best_viol = self.score(best)
        if best_sc[0] == 0 and best_sc[1] == 0:
            return best

        shift_ids = best.shift_ids()

        for _ in range(rounds):
            improved = False
            moves    = 0

            # Fokus pada personel yang benar-benar melanggar
            offenders = {k.split('_')[0] for k in best_viol
                         if '_' in k and k.split('_')[0] in best.roster}
            targets = [p for p in best.personnel if p.id in offenders]
            if not targets:
                targets = list(best.personnel)
            random.shuffle(targets)

            for p in targets:
                if moves >= max_moves:
                    break
                days = list(range(best.days))
                random.shuffle(days)

                for d in days:
                    if moves >= max_moves:
                        break
                    if best.is_locked(p.id, d):
                        continue

                    current = best.roster[p.id][d]
                    options = [s for s in shift_ids if s != current]
                    if current != OFF:
                        options.append(OFF)
                    random.shuffle(options)

                    for opt in options:
                        moves += 1
                        best.roster[p.id][d] = opt          # ubah in-place
                        sc, _, viol = self.score(best)
                        if sc < best_sc:
                            best_sc, best_viol = sc, viol
                            improved = True
                            break
                        best.roster[p.id][d] = current      # kembalikan

            # satu kali repair per ronde, terima hanya bila tetap lebih baik
            repaired = full_repair(best, self.C)
            sc_r, _, viol_r = self.score(repaired)
            if sc_r <= best_sc:
                best, best_sc, best_viol = repaired, sc_r, viol_r

            if not improved:
                break

        return best

    # ==============================================================
    # ZERO-HARD CLOSER
    # ==============================================================

    def _close_to_zero(self, sol: RosterSolution, fit: float, sc: Tuple,
                       max_passes: int = 12):
        """
        Tahap akhir khusus untuk MENGHABISKAN sisa pelanggaran hard.

        Pada titik ini pelanggaran biasanya tinggal sedikit dan terlokalisasi,
        sehingga strategi paling efektif adalah menyerang slot pelanggar satu
        per satu:

          1. Local search terarah pada personel yang melanggar.
          2. Bila masih ada, coba jadikan slot pelanggar OFF - selalu layak
             dan langsung menghapus pelanggaran aturan kerja. Soft constraint
             boleh memburuk; urutan leksikografis menjamin hard tetap menang.

        Berhenti begitu hard = 0 atau tidak ada lagi perbaikan.
        """
        best, best_fit, best_sc = sol, fit, sc

        for _ in range(max_passes):
            if best_sc[0] == 0:
                break

            cand = self._local_search(best, rounds=2)
            sc2, fit2, _ = self.score(cand)
            if sc2 < best_sc:
                best, best_fit, best_sc = cand, fit2, sc2
                continue

            # --- last resort: kosongkan slot yang melanggar ---------
            _, viol = self.eval.evaluate(best)
            offenders = sorted({k.split('_')[0] for k in viol
                                if '_' in k and k.split('_')[0] in best.roster})
            if not offenders:
                break

            improved = False

            # (a) kosongkan slot pelanggar aturan kerja personel
            for pid in offenders:
                for d in range(best.days):
                    if best.is_locked(pid, d) or best.roster[pid][d] == OFF:
                        continue
                    prev = best.roster[pid][d]
                    best.roster[pid][d] = OFF
                    sc3, fit3, _ = self.score(best)
                    if sc3[0] < best_sc[0]:          # hard berkurang -> terima
                        best_sc, best_fit = sc3, fit3
                        improved = True
                    else:
                        best.roster[pid][d] = prev

            # (b) ISI shift yang kekurangan personel. Pelanggaran
            # min_staffing / tip_feasible tidak bisa diperbaiki dengan
            # mengosongkan slot - justru butuh tambahan orang.
            if self._fill_understaffed(best, best_sc):
                sc4, fit4, _ = self.score(best)
                if sc4 < best_sc:
                    best_sc, best_fit = sc4, fit4
                    improved = True

            if not improved:
                break

        return best, best_fit, best_sc

    def _polish_soft(self, sol: RosterSolution, fit: float, sc: Tuple,
                     rounds: int = 3):
        """
        Perbaiki soft constraint TANPA mengorbankan hard.

        Dijalankan setelah hard = 0. Beberapa soft constraint - terutama
        `weekend_off` - tidak tertangani oleh improvisasi biasa karena siklus
        kerja-libur berulang tiap 7 hari, sehingga personel dengan fase
        tertentu selalu libur di hari kerja. Perbaikannya bukan mengubah satu
        sel, melainkan MENUKAR jadwal dua personel pada hari yang sama:
        yang satu butuh libur akhir pekan, yang lain sudah berlebih.

        Pertukaran hanya diterima bila skor leksikografis membaik, sehingga
        hard mustahil bertambah.
        """
        best, best_fit, best_sc = sol, fit, sc
        if best_sc[0] > 0:
            return best, best_fit, best_sc

        C = self.C
        akhir_pekan = [d for d in range(best.days)
                       if is_weekend(d, self.eval.first_weekday)]
        if not akhir_pekan:
            return best, best_fit, best_sc

        _, viol0 = self.eval.evaluate(best)
        wo_now = self.eval.summarize(viol0).get('weekend_off', 0)

        for _ in range(rounds):
            improved = False

            # hitung libur akhir pekan tiap personel
            libur = {}
            for p in best.personnel:
                sch = best.roster[p.id]
                libur[p.id] = sum(1 for d in akhir_pekan if sch[d] in NON_WORK)

            butuh = [p for p in best.personnel
                     if libur[p.id] < C.min_weekend_off]
            lebih = [p for p in best.personnel
                     if libur[p.id] > C.min_weekend_off]
            if not butuh or not lebih:
                break

            for pa in butuh:
                for d in akhir_pekan:
                    if best.is_locked(pa.id, d) or best.roster[pa.id][d] in NON_WORK:
                        continue
                    shift_a = best.roster[pa.id][d]

                    for pb in lebih:
                        if pb.sector != pa.sector or pb.id == pa.id:
                            continue
                        if best.is_locked(pb.id, d):
                            continue
                        if best.roster[pb.id][d] not in NON_WORK:
                            continue

                        # Tukar: pa libur, pb menggantikan shift pa.
                        # Karena pb mengisi slot yang ditinggalkan, jumlah
                        # personel per shift TIDAK berubah - understaffed
                        # tetap sama dan hanya weekend_off yang bergerak.
                        best.roster[pa.id][d] = OFF
                        best.roster[pb.id][d] = shift_a
                        sc2, fit2, viol2 = self.score(best)
                        wo2 = self.eval.summarize(viol2).get('weekend_off', 0)

                        # Terima bila skor keseluruhan membaik, ATAU bila
                        # weekend_off berkurang tanpa menambah hard dan tanpa
                        # memperburuk total soft. Syarat wo2 < wo_now menjaga
                        # loop tetap berhenti (nilainya menurun monoton).
                        if sc2 < best_sc or (sc2[0] == 0 and wo2 < wo_now
                                             and sc2[1] <= best_sc[1]):
                            best_sc, best_fit, wo_now = sc2, fit2, wo2
                            improved = True
                            break
                        # batalkan
                        best.roster[pa.id][d] = shift_a
                        best.roster[pb.id][d] = OFF
                    else:
                        continue
                    break

            if not improved:
                break

        return best, best_fit, best_sc

    def _fill_understaffed(self, sol: RosterSolution, cur_sc: Tuple) -> bool:
        """
        Cari shift-hari yang di bawah minimum, lalu tarik personel yang
        sedang OFF ke sana selama total hard violation tidak bertambah.
        """
        C       = self.C
        shifts  = sol.shifts()
        sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']
        by_id   = {p.id: p for p in sol.personnel}
        changed = False
        best_sc = cur_sc

        for d in range(sol.days):
            for sec in sectors:
                counts = _day_counts(sol, d, sec)
                for s in shifts:
                    n = counts.get(s.id, 0)
                    if n <= 0 or n >= C.min_controllers_per_shift:
                        continue

                    pool = [p for p in sol.personnel
                            if p.sector == sec
                            and sol.roster[p.id][d] == OFF
                            and not sol.is_locked(p.id, d)]
                    for p in pool:
                        if counts.get(s.id, 0) >= C.min_controllers_per_shift:
                            break
                        sol.roster[p.id][d] = s.id
                        sc, _, _ = self.score(sol)
                        if sc < best_sc:
                            best_sc = sc
                            counts[s.id] = counts.get(s.id, 0) + 1
                            changed = True
                        else:
                            sol.roster[p.id][d] = OFF
        return changed

    # ==============================================================
    # PERTURBATION - diversifikasi saat stagnan
    # ==============================================================

    def _perturb(self, sol: RosterSolution) -> RosterSolution:
        new_sol   = sol.clone()
        protected = compute_protected_days(sol)
        shifts    = sol.shifts()
        min_g     = self.C.min_rest_between_shifts

        for p in sol.personnel:
            for d in range(sol.days):
                if sol.is_locked(p.id, d):
                    continue
                if d in protected.get(p.id, set()):
                    continue
                if random.random() > self.perturb_rate:
                    continue

                prev_sid = new_sol.roster[p.id][d - 1] if d > 0 else OFF
                allowed  = [s.id for s in shifts
                            if new_sol.allowed_after(prev_sid, s.id, min_g)]
                new_sol.roster[p.id][d] = random.choice(allowed + [OFF]) if allowed else OFF

        return full_repair(new_sol, self.C)

    # ==============================================================
    # MAIN LOOP
    # ==============================================================

    def optimize(self, personnel: List[ATCPersonnel], days: int,
                 category: str, progress_callback=None
                 ) -> Tuple[RosterSolution, List[float]]:

        import time as _time
        _t_start = _time.time()

        self.HMCR = self._hmcr_init
        self.PAR  = self._par_init
        self.convergence_history = []
        self.hard_history        = []
        self.iteration_log       = []
        self.converged_at        = 0

        shifts = self.shifts_override or build_shifts(category, None, self.C)
        sectors = sorted({p.sector for p in personnel}) or ['TWR']
        min_needed = len(shifts) * self.C.min_controllers_per_shift * len(sectors)
        if len(personnel) < min_needed:
            raise ValueError(
                "Butuh minimal %d personel (%d shift x %d min/shift x %d sektor). "
                "Tersedia: %d." % (min_needed, len(shifts),
                                   self.C.min_controllers_per_shift,
                                   len(sectors), len(personnel)))

        sep = '=' * 68
        print("\n%s" % sep)
        print("  HARMONY SEARCH ALGORITHM - ATC Rostering")
        print("  AirNav Indonesia - Fatigue Management 2025-2029")
        print("  %s" % ('-' * 64))
        print("  Personel: %d  |  Hari: %d  |  Kategori: %s  |  Sektor: %s"
              % (len(personnel), days, category.upper(), ', '.join(sectors)))
        print("  HMS=%d  HMCR=%.2f->%.2f  PAR=%.2f->%.2f  NI=%d"
              % (self.HMS, self._hmcr_init, self._hmcr_max,
                 self._par_init, self._par_min, self.NI))
        print("%s\n" % sep)

        print("[HSA] Step 2: Inisialisasi Harmony Memory...")
        self._hm_init(personnel, days, category)
        best_sol, best_fit, best_sc = self._hm_best()
        print("[HSA]   Terbaik : fitness=%.4f  hard=%d  soft=%d"
              % (best_fit, best_sc[0], best_sc[1]))

        self.convergence_history = [best_fit]
        self.hard_history        = [best_sc[0]]
        stagnant = 0

        print("[HSA] Step 3-4: Improvisasi (%d iterasi)..." % self.NI)
        print("[HSA] %5s | %8s | %6s | %6s | %s"
              % ('Iter', 'Fitness', 'Hard', 'Soft', 'Catatan'))

        for it in range(self.NI):
            self._adapt(it)
            note = ''

            # --- diversifikasi bila stagnan --------------------------
            if stagnant and stagnant % self.perturb_every == 0:
                cand = self._perturb(best_sol)
                sc, fit, _ = self.score(cand)
                if sc < best_sc:
                    best_sol, best_fit, best_sc = cand.clone(), fit, sc
                    self._hm_update(cand, fit, sc)
                    note = 'PERTURB*'
                else:
                    note = 'perturb'

            # --- restart bila stagnan sangat lama --------------------
            if stagnant >= self.restart_after:
                self._hm_restart(personnel, days, category,
                                 best_sol, best_fit, best_sc)
                stagnant = 0
                note = 'RESTART'

            # --- Step 3: improvisasi ---------------------------------
            new_sol = self._improvise(best_sol)
            sc, fit, viol = self.score(new_sol)

            # --- Step 4: update HM -----------------------------------
            self._hm_update(new_sol, fit, sc)

            if sc < best_sc:
                best_sol, best_fit, best_sc = new_sol.clone(), fit, sc
                stagnant = 0
                self.converged_at = it + 1
                note += '*'
            else:
                stagnant += 1

            # --- local search berkala pada solusi terbaik ------------
            if self.local_search_every and (it + 1) % self.local_search_every == 0:
                if best_sc[0] > 0:      # hanya bila masih ada hard violation
                    cand = self._local_search(best_sol, rounds=1)
                    sc2, fit2, _ = self.score(cand)
                    if sc2 < best_sc:
                        best_sol, best_fit, best_sc = cand.clone(), fit2, sc2
                        self._hm_update(cand, fit2, sc2)
                        stagnant = 0
                        note += ' LS*'

            if (it + 1) % self.reinject == 0:
                self._hm_reinject(best_sol, best_fit, best_sc)

            self.convergence_history.append(best_fit)
            self.hard_history.append(best_sc[0])
            self.iteration_log.append({
                'iteration':    it + 1,
                'fitness':      round(fit, 4),
                'best_fitness': round(best_fit, 4),
                'hard':         best_sc[0],
                'soft':         best_sc[1],
                'violations':   len(viol),
                'hmcr':         round(self.HMCR, 4),
                'par':          round(self.PAR, 4),
            })

            if progress_callback and (it % 5 == 0 or it == self.NI - 1):
                progress_callback({
                    'iteration':    it + 1,
                    'total':        self.NI,
                    'best_fitness': round(best_fit, 4),
                    'hard':         best_sc[0],
                    'soft':         best_sc[1],
                    'violations':   len(viol),
                    'progress_pct': round((it + 1) / self.NI * 100, 1),
                })

            if note or it % 25 == 0:
                print("[HSA] %5d | %8.4f | %6d | %6d | %s"
                      % (it + 1, best_fit, best_sc[0], best_sc[1], note))

            # --- kriteria berhenti -----------------------------------
            if best_sc[0] == 0 and best_fit >= self.target_fitness:
                print("\n[HSA] * Zero hard violation & fitness target tercapai "
                      "pada iterasi %d" % (it + 1))
                break

        # --- polishing akhir: kejar nol pelanggaran hard -------------
        if best_sc[0] > 0:
            print("\n[HSA] Polishing akhir: mengejar nol pelanggaran hard...")
            best_sol, best_fit, best_sc = self._close_to_zero(
                best_sol, best_fit, best_sc)

        # Setelah hard nol, rapikan soft constraint yang butuh pertukaran
        # antar personel (mis. pemerataan libur akhir pekan).
        if best_sc[0] == 0 and best_sc[1] > 0:
            print("[HSA] Polishing soft constraint (pemerataan libur)...")
            sebelum = best_sc[1]
            best_sol, best_fit, best_sc = self._polish_soft(
                best_sol, best_fit, best_sc)
            if best_sc[1] < sebelum:
                print("[HSA]   soft: %d -> %d" % (sebelum, best_sc[1]))

        self.elapsed = _time.time() - _t_start

        _, final_viol = self.eval.evaluate(best_sol)
        vs = self.eval.summarize(final_viol)

        print("\n%s" % sep)
        print("  HASIL AKHIR")
        print("  %s" % ('-' * 64))
        print("  Fitness            : %.4f (%.1f%%)" % (best_fit, best_fit * 100))
        print("  Hard violations    : %d" % best_sc[0])
        print("  Soft violations    : %d" % best_sc[1])
        print("  %s" % ('-' * 64))
        for k in self.eval.HARD_KEYS:
            print("  [Hard] %-18s : %d" % (k, vs.get(k, 0)))
        for k in self.eval.SOFT_KEYS:
            print("  [Soft] %-18s : %d" % (k, vs.get(k, 0)))
        print("%s\n" % sep)

        return best_sol, self.convergence_history

    # ==============================================================
    # STATISTIK
    # ==============================================================

    def get_statistics(self, sol: RosterSolution) -> Dict:
        fitness, violations = self.eval.evaluate(sol)
        summary = self.eval.summarize(violations)
        shifts  = sol.shifts()
        sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']

        hard = sum(summary.get(k, 0) for k in self.eval.HARD_KEYS)
        soft = sum(summary.get(k, 0) for k in self.eval.SOFT_KEYS)

        stats: Dict[str, Any] = {
            'fitness':           round(fitness, 4),
            'fitness_pct':       round(fitness * 100, 1),
            'violations':        violations,
            'total_violations':  len(violations),
            'hard_violations':   hard,
            'soft_violations':   soft,
            'personnel_count':   len(sol.personnel),
            'days':              sol.days,
            'category':          sol.category,
            'sectors':           sectors,
            'violation_summary': summary,
            'hard_keys':         list(self.eval.HARD_KEYS),
            'soft_keys':         list(self.eval.SOFT_KEYS),
        }

        # distribusi shift
        dist = {s.id: 0 for s in shifts}
        dist.update({OFF: 0, LEAVE: 0, PERMIT: 0, TRAINING: 0, SICK: 0})
        for p in sol.personnel:
            for sid in sol.roster[p.id]:
                if sid in dist:
                    dist[sid] += 1
        total_work = sum(dist.get(s.id, 0) for s in shifts)
        stats['shift_distribution'] = dist
        stats['shift_pct'] = {
            s.id: round(dist.get(s.id, 0) / total_work * 100, 1) if total_work else 0.0
            for s in shifts
        }

        # staffing harian (total & per sektor)
        daily = []
        for d in range(sol.days):
            row: Dict[str, Any] = {'day': d + 1}
            for s in shifts:
                row[s.id] = 0
            per_sec: Dict[str, Dict[str, int]] = {}
            for sec in sectors:
                per_sec[sec] = {s.id: 0 for s in shifts}
            for p in sol.personnel:
                sid = sol.roster[p.id][d]
                if sid in row:
                    row[sid] += 1
                    per_sec[p.sector][sid] = per_sec[p.sector].get(sid, 0) + 1
            row['by_sector'] = per_sec
            daily.append(row)
        stats['daily_staffing'] = daily

        # statistik per personel
        night_ids = {s.id for s in shifts if s.is_night}
        pstats = []
        max_hours = 0.0
        for p in sol.personnel:
            sch = sol.roster[p.id]
            hours = sum(sol.get_shift(s).duration for s in sch if sol.get_shift(s))
            max_hours = max(max_hours, hours)
            pstats.append({
                'id': p.id, 'name': p.name, 'category': p.category,
                'sector': p.sector,
                'work_days':     sum(1 for s in sch if s not in NON_WORK),
                'leave_days':    sch.count(LEAVE),
                'permit_days':   sch.count(PERMIT),
                'training_days': sch.count(TRAINING),
                'sick_days':     sch.count(SICK),
                'off_days':      sch.count(OFF),
                'night_shifts':  sum(1 for s in sch if s in night_ids),
                'total_hours':   round(hours, 1),
                'schedule':      sch,
                'shift_dist':    {s.id: sch.count(s.id) for s in shifts},
                'violations':    {k: v for k, v in violations.items()
                                  if k.startswith(p.id + '_')},
            })
        stats['personnel_stats'] = pstats
        stats['max_hours'] = round(max_hours, 1)
        return stats


# ------------------------------------------------------------------
def _gap_ok(sol: RosterSolution, curr_sid: str,
            next_shift: Shift, min_gap: float) -> bool:
    curr = sol.get_shift(curr_sid)
    if not curr:
        return True
    return curr.rest_gap_to_next_day(next_shift) >= min_gap
