"""
Fondasi bersama untuk seluruh optimizer rostering shift kerja.

Semua algoritma pembanding (HSA, GA, NSGA-II, KMA, VNS) memakai:
  - representasi solusi yang sama  : RosterSolution
  - fungsi evaluasi yang sama      : ConstraintEvaluator
  - kunci perbandingan yang sama   : score() lexicographic (hard, soft, -fitness)

Keseragaman ini adalah syarat perbandingan yang adil: perbedaan hasil
antar algoritma murni berasal dari strategi pencarian, bukan dari
perbedaan cara menilai solusi.
"""

import random
from typing import List, Tuple, Dict

from .constraints import (
    RosterConstraints, Personnel, RosterSolution, Shift,
    NON_WORK, OFF,
    ConstraintEvaluator, build_shifts,
    generate_initial_roster, full_repair,
    compute_protected_days, safe_to_assign, _day_counts,
)


class BaseOptimizer:
    """
    Kerangka bersama seluruh optimizer.

    Subclass wajib mengimplementasikan optimize() dengan tanda tangan:
        optimize(personnel, days, category, progress_callback=None)
            -> (RosterSolution, List[float])
    """

    # Nama yang dipakai di tabel perbandingan dan UI
    name  = 'BASE'
    label = 'Base Optimizer'

    def __init__(self,
                 constraints:    RosterConstraints = None,
                 weights:        Dict[str, float] = None,
                 ni:             int = 400,
                 target_fitness: float = 0.999,
                 first_weekday:  int = 0,
                 shifts:         List[Shift] = None,
                 seed:           int = None,
                 fitness_mode:   str = 'paper',
                 calibration:    Dict[str, float] = None,
                 custom_rules:   List[Dict] = None,
                 disabled_keys:  List[str] = None):

        self.C    = constraints or RosterConstraints()
        # Mode fitness dan skala kalibrasi diteruskan ke evaluator. Karena
        # seluruh algoritma memakai kelas evaluator yang sama, nilai yang
        # sama di sini menjamin fitness tetap sebanding antar algoritma.
        self.eval = ConstraintEvaluator(self.C, weights, first_weekday,
                                        fitness_mode=fitness_mode,
                                        calibration=calibration,
                                        custom_rules=custom_rules,
                                        disabled_keys=disabled_keys)
        self.shifts_override = shifts

        self.NI             = ni
        self.fitness_mode   = fitness_mode
        # Kriteria berhenti dini bergantung pada skala fitness. Mode
        # 'paper' tidak ternormalisasi (nilainya bisa ribuan), sehingga
        # ambang 0,999 akan langsung terpicu begitu solusi feasible dan
        # menghentikan pencarian terlalu awal. Pada mode itu ambangnya
        # dinonaktifkan; penghentian sepenuhnya bergantung pada NI.
        if fitness_mode == 'paper':
            self.target_fitness = float('inf')
        else:
            self.target_fitness = target_fitness
        self.seed           = seed

        # Riwayat untuk convergence curve dan analisis
        self.convergence_history: List[float] = []
        self.hard_history:        List[int]   = []
        self.soft_history:        List[int]   = []
        self.iteration_log:       List[Dict]  = []
        self.eval_count:          int         = 0
        self.elapsed:             float       = 0.0
        # Iterasi saat solusi terbaik terakhir kali membaik. Dipakai sebagai
        # metrik "kecepatan konvergensi" pada tabel perbandingan.
        self.converged_at:        int         = 0

    # ==============================================================
    # SCORING - identik untuk semua algoritma
    # ==============================================================

    def score(self, sol: RosterSolution) -> Tuple[Tuple[int, int, float], float, Dict[str, int]]:
        """
        Kunci perbandingan solusi. Semakin KECIL semakin baik.

        Lexicographic: hard constraint mendominasi, artinya solusi dengan
        hard violation lebih sedikit selalu menang berapa pun nilai soft-nya.
        Ini menegakkan feasibility rules dari proposal (Bab 2.1).
        """
        fit, viol = self.eval.evaluate(sol)
        summary   = self.eval.summarize(viol)
        hard = sum(summary.get(k, 0) for k in self.eval.HARD_KEYS)
        soft = sum(summary.get(k, 0) for k in self.eval.SOFT_KEYS)
        self.eval_count += 1
        return (hard, soft, -fit), fit, viol

    def objectives(self, sol: RosterSolution) -> Tuple[float, float]:
        """
        Dua tujuan untuk optimasi multi-objective (dipakai NSGA-II).

        f1 = jumlah pelanggaran hard constraint  (minimasi)
        f2 = total penalti soft constraint        (minimasi)

        Keduanya diturunkan dari evaluator yang sama dengan score(),
        sehingga NSGA-II menilai solusi dengan ukuran yang konsisten.
        """
        viol, _ = self.eval.evaluate_detail(sol)
        summary = self.eval.summarize(viol)
        hard = sum(summary.get(k, 0) for k in self.eval.HARD_KEYS)
        soft_pen = sum(summary.get(k, 0) * self.eval.W.get(k, 0.0)
                       for k in self.eval.SOFT_KEYS)
        self.eval_count += 1
        return float(hard), float(soft_pen)

    # ==============================================================
    # VALIDASI & PERSIAPAN
    # ==============================================================

    def _prepare(self, personnel: List[Personnel], days: int, category: str):
        """Validasi kecukupan personel dan reset riwayat. Dipanggil di awal optimize()."""
        if self.seed is not None:
            random.seed(self.seed)

        shifts  = self.shifts_override or build_shifts(category, None, self.C)
        sectors = sorted({p.sector for p in personnel}) or ['UMUM']
        min_needed = len(shifts) * self.C.min_controllers_per_shift * len(sectors)
        if len(personnel) < min_needed:
            raise ValueError(
                "Butuh minimal %d personel (%d shift x %d min/shift x %d tim). "
                "Tersedia: %d." % (min_needed, len(shifts),
                                   self.C.min_controllers_per_shift,
                                   len(sectors), len(personnel)))

        self.convergence_history = []
        self.hard_history        = []
        self.soft_history        = []
        self.iteration_log       = []
        self.eval_count          = 0
        self.converged_at        = 0
        return shifts, sectors

    def _record(self, it: int, best_fit: float, best_sc: Tuple, note: str = ''):
        """Catat satu iterasi ke riwayat convergence."""
        self.convergence_history.append(best_fit)
        self.hard_history.append(best_sc[0])
        self.soft_history.append(best_sc[1])
        self.iteration_log.append({
            'iteration':    it,
            'best_fitness': round(best_fit, 4),
            'hard':         best_sc[0],
            'soft':         best_sc[1],
            'note':         note,
        })

    def _emit(self, progress_callback, it: int, best_fit: float, best_sc: Tuple):
        """
        Kirim progres ke UI bila ada callback.

        Bentuk payload dijaga IDENTIK dengan yang dikirim HSA, termasuk
        kunci 'violations', agar front-end dan endpoint job tidak perlu
        membedakan algoritma yang sedang berjalan.
        """
        if not progress_callback:
            return
        progress_callback({
            'algorithm':    self.name,
            'iteration':    it,
            'total':        self.NI,
            'best_fitness': round(best_fit, 4),
            'hard':         best_sc[0],
            'soft':         best_sc[1],
            'violations':   best_sc[0] + best_sc[1],
            'progress_pct': round(it / max(self.NI, 1) * 100, 1),
        })

    # ==============================================================
    # OPERATOR SOLUSI BERSAMA
    # ==============================================================

    def random_solution(self, personnel, days, category, seed=None) -> RosterSolution:
        """Bangkitkan satu solusi awal yang sudah direpair."""
        return generate_initial_roster(
            personnel, days, category,
            seed=seed if seed is not None else random.randint(1, 10 ** 6),
            C=self.C, shifts=self.shifts_override)

    def allowed_shifts_at(self, sol: RosterSolution, p: Personnel,
                          d: int) -> List[str]:
        """
        Daftar shift yang boleh ditempatkan pada (personel p, hari d)
        dengan mempertimbangkan shift hari sebelum dan sesudah.

        Dipakai bersama oleh operator mutasi NSGA-II, gerakan KMA, dan
        repair bersama agar semuanya menghasilkan kandidat yang setara valid.
        """
        shifts = sol.shifts()
        min_g  = self.C.min_rest_between_shifts
        days   = sol.days

        prev_sid = sol.roster[p.id][d - 1] if d > 0 else OFF
        next_sid = sol.roster[p.id][d + 1] if d + 1 < days else OFF

        allowed = [s.id for s in shifts
                   if sol.allowed_after(prev_sid, s.id, min_g)]

        if next_sid not in NON_WORK:
            nxt = sol.get_shift(next_sid)
            if nxt:
                allowed = [sid for sid in allowed
                           if _gap_ok(sol, sid, nxt, min_g)]
        return allowed

    def mutate(self, sol: RosterSolution, rate: float = 0.10,
               repair: bool = True) -> RosterSolution:
        """
        Mutasi acak terarah: ubah sebagian sel roster ke shift yang valid.

        Hari terkunci (cuti/izin/diklat/sakit) dan hari terproteksi tidak
        pernah disentuh, sehingga data input pengguna selalu dihormati.
        """
        new_sol   = sol.clone()
        protected = compute_protected_days(sol)

        for p in sol.personnel:
            for d in range(sol.days):
                if sol.is_locked(p.id, d):
                    continue
                if d in protected.get(p.id, set()):
                    continue
                if random.random() > rate:
                    continue

                allowed = self.allowed_shifts_at(new_sol, p, d)
                if not allowed:
                    new_sol.roster[p.id][d] = OFF
                    continue

                chosen = random.choice(allowed + [OFF])
                if chosen not in NON_WORK and not safe_to_assign(new_sol, p, d, chosen):
                    chosen = OFF
                new_sol.roster[p.id][d] = chosen

        return full_repair(new_sol, self.C) if repair else new_sol

    def crossover(self, parent_a: RosterSolution,
                  parent_b: RosterSolution) -> RosterSolution:
        """
        Uniform crossover per personel.

        Jadwal satu personel diwarisi utuh dari salah satu induk, bukan
        dipotong per hari. Alasannya: constraint kerja shift (hari kerja berturut,
        jeda antar shift, aturan dinas malam) bersifat berurutan sepanjang
        baris personel, sehingga memotong di tengah baris hampir selalu
        merusak pola yang sudah valid.

        Operator ini dipakai BERSAMA oleh GA dan NSGA-II. Dengan begitu
        perbandingan keduanya mengisolasi perbedaan mekanisme SELEKSI,
        bukan perbedaan operator genetik.
        """
        child = parent_a.clone()

        for p in parent_a.personnel:
            if random.random() < 0.5:
                child.roster[p.id] = parent_b.roster[p.id].copy()

        # Hari terkunci selalu mengikuti data asli, bukan hasil warisan
        for p in parent_a.personnel:
            for d in range(parent_a.days):
                if parent_a.is_locked(p.id, d):
                    child.roster[p.id][d] = parent_a.roster[p.id][d]

        return full_repair(child, self.C)

    def most_needed_shift(self, allowed: List[str], sol: RosterSolution,
                          d: int, sector: str) -> str:
        """Pilih shift yang paling kekurangan orang pada hari d di tim tsb."""
        counts = _day_counts(sol, d, sector)
        return min(allowed, key=lambda s: counts.get(s, 0))

    # ==============================================================
    # STATISTIK - didelegasikan ke implementasi bersama
    # ==============================================================

    def get_statistics(self, sol: RosterSolution) -> Dict:
        from .stats import build_statistics
        return build_statistics(self.eval, sol)

    def optimize(self, personnel, days, category, progress_callback=None):
        raise NotImplementedError


# ------------------------------------------------------------------
def _gap_ok(sol: RosterSolution, curr_sid: str,
            next_shift: Shift, min_gap: float) -> bool:
    """Cek jeda istirahat antara shift hari ini dan shift besok."""
    curr = sol.get_shift(curr_sid)
    if not curr:
        return True
    return curr.rest_gap_to_next_day(next_shift) >= min_gap
