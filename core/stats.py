"""
Statistik roster - dipakai bersama oleh seluruh optimizer.

Diekstrak dari HarmonySearchOptimizer.get_statistics() agar HSA, NSGA-II,
KMA, dan VNS menghasilkan struktur statistik yang identik. Dengan
begitu template web dan tabel perbandingan tidak perlu tahu algoritma apa
yang dipakai.
"""

from typing import Dict, Any

from .constraints import (
    RosterSolution, ConstraintEvaluator,
    NON_WORK, OFF, LEAVE, PERMIT, TRAINING, SICK,
)


def build_statistics(evaluator: ConstraintEvaluator,
                     sol: RosterSolution) -> Dict[str, Any]:
    """Ringkasan lengkap satu solusi roster: fitness, pelanggaran, distribusi."""
    fitness, violations = evaluator.evaluate(sol)
    summary = evaluator.summarize(violations)
    shifts  = sol.shifts()
    sectors = sorted({p.sector for p in sol.personnel}) or ['TWR']

    hard = sum(summary.get(k, 0) for k in evaluator.HARD_KEYS)
    soft = sum(summary.get(k, 0) for k in evaluator.SOFT_KEYS)

    stats: Dict[str, Any] = {
        'fitness':           round(fitness, 4),
        'fitness_pct':       round(fitness * 100, 1),
        'violations':        violations,
        # Selaraskan dengan ringkasan pada tab Pelanggaran. `violations`
        # mentah memiliki key terpisah untuk setiap personel, sedangkan UI
        # menampilkan agregat hard + soft berdasarkan jenis constraint.
        'total_violations':  hard + soft,
        'hard_violations':   hard,
        'soft_violations':   soft,
        'personnel_count':   len(sol.personnel),
        'days':              sol.days,
        'category':          sol.category,
        'sectors':           sectors,
        'violation_summary': summary,
        'hard_keys':         list(evaluator.HARD_KEYS),
        'soft_keys':         list(evaluator.SOFT_KEYS),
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
