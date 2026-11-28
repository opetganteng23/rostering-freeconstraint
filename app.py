"""
ATC Rostering System - Flask Web Application
Harmony Search Algorithm (HSA)
AirNav Indonesia - Fatigue Management 2025-2029

Seluruh nilai constraint dikirim dari web (lihat /api/constraints/schema),
sehingga perubahan angka tidak memerlukan perubahan kode.
"""

from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import threading
import uuid
from datetime import datetime, date
import sys, os, traceback
import functools
import hmac
from typing import Dict, List, Any
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

from core.config import (
    CONSTRAINT_SCHEMA, WEIGHT_SCHEMA, SHIFT_SCHEMA, LOCATION_PRESETS,
    default_constraint_values, default_weight_values, sanitize_weights,
)
from core.constraints import (
    ATCConstraints, ATCPersonnel, make_constraints, build_shifts, CODE_LABEL,
    calibrate_normalization,
)
from core.harmony_search import HarmonySearchOptimizer
from core.hsa_pure import PureHarmonySearchOptimizer
from core.experiment import (
    SCENARIOS, all_scenarios, scenario_info, apply_scenario,
)
from core.nsga2 import NSGA2Optimizer
from core.ga import GeneticAlgorithmOptimizer
from core.vns import VNSOptimizer
from core.komodo import KomodoMlipirOptimizer
from core.custom_rules import RulesStore, RuleError, TEMPLATES
from core.rule_translator import translate_rule, TranslatorError, is_configured as translator_ready

# Registry algoritma yang dapat dipilih dari web.
# Kunci dipakai di request JSON, nilainya (label, kelas).
# KMA adalah algoritma UTAMA untuk membuat roster di web. Algoritma lain
# tetap tersedia sebagai pembanding (menu Perbandingan dan bench.py).
DEFAULT_ALGORITHM = 'kma'

ALGORITHMS = {
    'kma':      ('KMA - Komodo Mlipir Algorithm',                 KomodoMlipirOptimizer),
    'hsa':      ('HSA - Harmony Search Algorithm (murni)',        PureHarmonySearchOptimizer),
    'ga':       ('GA - Genetic Algorithm (klasik)',               GeneticAlgorithmOptimizer),
    'nsga2':    ('NSGA-II - Multi-Objective Genetic Algorithm',   NSGA2Optimizer),
    'vns':      ('VNS - Variable Neighborhood Search',            VNSOptimizer),
}

# Seluruh algoritma di atas ikut dalam perbandingan.
# Catatan: varian HSA yang diperkuat (HarmonySearchOptimizer) sengaja TIDAK
# ditawarkan di web karena perannya hanya sebagai pembanding ablation.
COMPARE_DEFAULT = list(ALGORITHMS.keys())

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'change-this-secret-key')

jobs: Dict[str, Dict[str, Any]] = {}

# Aturan tambahan (teks bebas) yang ditetapkan admin. Disimpan permanen di
# file JSON sehingga berlaku untuk seluruh proses optimasi berikutnya.
RULES_FILE = os.environ.get('RULES_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'rules.json')
rules_store = RulesStore(RULES_FILE)
_jobs_lock = threading.Lock()


def _admin_password_configured():
    return bool(os.environ.get('ADMIN_USERNAME') and
                os.environ.get('ADMIN_PASSWORD'))


def _is_admin():
    return session.get('is_admin') is True


def _admin_required_json():
    return jsonify({
        'error': 'Fitur ini hanya dapat digunakan oleh admin.',
        'admin_required': True,
    }), 403


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not _is_admin():
            if request.accept_mimetypes.accept_html and not request.path.startswith('/api/'):
                return redirect(url_for('index', admin_required='1'))
            return _admin_required_json()
        return view(*args, **kwargs)
    return wrapped


@app.route('/admin/status')
def admin_status():
    return jsonify({
        'authenticated': _is_admin(),
        'configured': _admin_password_configured(),
    })


@app.route('/admin/login', methods=['POST'])
def admin_login():
    data = request.json or {}
    supplied_username = str(data.get('username') or '')
    supplied = str(data.get('password') or '')
    configured_username = os.environ.get('ADMIN_USERNAME', '')
    configured = os.environ.get('ADMIN_PASSWORD', '')
    if not configured_username or not configured:
        return jsonify({
            'error': 'ADMIN_USERNAME dan ADMIN_PASSWORD belum dikonfigurasi.'
        }), 503
    if (not hmac.compare_digest(supplied_username, configured_username) or
            not hmac.compare_digest(supplied, configured)):
        return jsonify({'error': 'Username atau password admin salah.'}), 401
    session['is_admin'] = True
    return jsonify({'authenticated': True})


@app.route('/admin/logout', methods=['POST'])
def admin_logout():
    session.pop('is_admin', None)
    return jsonify({'authenticated': False})


# ==================================================================
# HELPERS
# ==================================================================

def _day_list(raw, days: int) -> List[int]:
    """Ubah daftar tanggal 1-based dari web menjadi indeks 0-based."""
    out = []
    for d in raw or []:
        try:
            v = int(d)
        except (TypeError, ValueError):
            continue
        if 1 <= v <= days:
            out.append(v - 1)
    return sorted(set(out))


def _build_personnel(personnel_data, category: str, days: int) -> List[ATCPersonnel]:
    out = []
    for i, p in enumerate(personnel_data):
        out.append(ATCPersonnel(
            id            = str(p.get('id') or 'P%02d' % (i + 1)),
            name          = str(p.get('name') or 'Controller %d' % (i + 1)),
            category      = category,
            ratings       = p.get('ratings') or ['TWR'],
            sector        = str(p.get('sector') or (p.get('ratings') or ['TWR'])[0]),
            leave_days    = _day_list(p.get('leave_days'), days),
            permit_days   = _day_list(p.get('permit_days'), days),
            training_days = _day_list(p.get('training_days'), days),
            sick_days     = _day_list(p.get('sick_days'), days),
        ))
    return out


def _first_weekday(month_str: str) -> int:
    """0=Senin .. 6=Minggu untuk tanggal 1 pada bulan yang dipilih."""
    try:
        y, m = month_str.split('-')
        return date(int(y), int(m), 1).weekday()
    except Exception:
        return 0


# ==================================================================
# ROUTES
# ==================================================================

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/constraints/schema')
def api_constraint_schema():
    """
    Skema lengkap constraint + bobot + shift + preset lokasi.
    Web membangun form pengaturan secara otomatis dari sini, sehingga
    menambah constraint cukup dilakukan di core/config.py.
    """
    return jsonify({
        'constraints': CONSTRAINT_SCHEMA,
        'weights':     WEIGHT_SCHEMA,
        'shifts':      SHIFT_SCHEMA,
        'presets':     LOCATION_PRESETS,
        'defaults':    default_constraint_values(),
        'weight_defaults': default_weight_values(),
        'day_codes':   CODE_LABEL,
    })


@app.route('/api/algorithms')
def api_algorithms():
    """Daftar algoritma yang tersedia untuk optimisasi."""
    return jsonify({
        'algorithms': [
            {'key': k, 'label': v[0], 'name': v[1].name}
            for k, v in ALGORITHMS.items()
        ],
        'default': DEFAULT_ALGORITHM,
    })


@app.route('/api/constraints')
def api_constraints():
    """Nilai constraint aktif (default dokumen)."""
    return jsonify(default_constraint_values())


def _calibrate(personnel, days, category, C, weights, shifts, custom_rules=None):
    """
    Hitung skala normalisasi bersama untuk satu permintaan.

    Dipanggil sekali per job, lalu dibagikan ke seluruh algoritma yang
    dijalankan dalam job itu - syarat agar fitness tetap sebanding.
    """
    try:
        return calibrate_normalization(personnel, days, category, C=C,
                                       weights=weights, samples=8,
                                       shifts=shifts, custom_rules=custom_rules)
    except Exception as e:
        print('[WARN] kalibrasi gagal (%s); memakai estimasi analitis.' % e)
        return None


def _build_optimizer(algo_key, C, weights, shifts, first_weekday, _f, days,
                     calibration=None, fitness_mode='paper', custom_rules=None):
    """
    Bangun optimizer sesuai algoritma yang dipilih pengguna.

    Parameter bersama (constraints, weights, shifts, awal pekan, jumlah
    iterasi) berlaku untuk semua algoritma. Parameter khas tiap algoritma
    dibaca dari algo_params lewat _f() dengan nilai default yang wajar,
    sehingga front-end cukup mengirim yang ingin diubah saja.
    """
    common = dict(
        constraints   = C,
        weights       = weights,
        shifts        = shifts,
        first_weekday = first_weekday,
        ni            = _f('ni', 400, int),
        fitness_mode  = fitness_mode,
        calibration   = calibration,
        custom_rules  = custom_rules,
    )

    if algo_key == 'hsa':
        # HSA murni: hanya parameter kanonik HSA.
        return PureHarmonySearchOptimizer(
            hms  = _f('hms', 20, int),
            hmcr = _f('hmcr', 0.90),
            par  = _f('par', 0.35),
            bw   = _f('bw', 0.30),
            **common)

    if algo_key == 'ga':
        # Operator genetik identik dengan NSGA-II; pembedanya hanya seleksi.
        return GeneticAlgorithmOptimizer(
            pop_size       = _f('pop_size', _f('hms', 20, int), int),
            crossover_rate = _f('crossover_rate', 0.90),
            mutation_rate  = _f('mutation_rate', 0.10),
            tournament_k   = _f('tournament_k', 3, int),
            elite_count    = _f('elite_count', 2, int),
            **common)

    if algo_key == 'nsga2':
        return NSGA2Optimizer(
            pop_size       = _f('pop_size', _f('hms', 20, int), int),
            crossover_rate = _f('crossover_rate', 0.90),
            mutation_rate  = _f('mutation_rate', 0.10),
            tournament_k   = _f('tournament_k', 2, int),
            **common)

    if algo_key == 'vns':
        return VNSOptimizer(
            k_max        = _f('vns_kmax', 4, int),
            local_rounds = _f('vns_rounds', 2, int),
            shake_base   = _f('shake_base', 0.05),
            **common)

    if algo_key == 'kma':
        return KomodoMlipirOptimizer(
            pop_size    = _f('pop_size', _f('hms', 20, int), int),
            big_portion = _f('big_portion', 0.5),
            mlipir_rate = _f('mlipir_rate', 0.5),
            adapt_pop   = bool(_f('adapt_pop', 1, int)),
            **common)

    raise ValueError('Algoritma tidak dikenal: %s' % algo_key)


@app.route('/api/optimize', methods=['POST'])
def api_optimize():
    """
    Mulai job optimisasi roster.

    Request JSON:
      category    : 'high' | 'medium' | 'low'
      days        : int (7-31)
      month       : 'YYYY-MM' (untuk penentuan akhir pekan)
      personnel   : [{id,name,ratings,sector,leave_days,permit_days,
                      training_days,sick_days}]
      constraints : {field: value}   <- angka constraint dari web
      weights     : {field: value}   <- bobot penalti dari web
      shifts      : [{id,name,start,end,is_night}]  <- jam shift dari web
      algo_params : {hms,ni,hmcr,par,hmcr_max,par_min,bias,reinject,
                     local_search,perturb_rate,restart_after}
    """
    data = request.json or {}

    category = data.get('category', 'high')
    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    # Constraint dan bobot adalah konfigurasi admin. Pengguna biasa selalu
    # memakai nilai resmi agar request manual tidak dapat melewati UI.
    C       = make_constraints(data.get('constraints') if _is_admin() else None)
    weights = sanitize_weights(data.get('weights') if _is_admin() else None)
    shifts  = build_shifts(category, data.get('shifts') if _is_admin() else None, C)

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    sectors    = sorted({p.sector for p in personnel}) or ['TWR']
    min_needed = len(shifts) * C.min_controllers_per_shift * len(sectors)
    if len(personnel) < min_needed:
        return jsonify({'error': (
            'Butuh minimal %d personel untuk kategori %s '
            '(%d shift x %d min/shift x %d sektor). Saat ini: %d personel.'
            % (min_needed, category.upper(), len(shifts),
               C.min_controllers_per_shift, len(sectors), len(personnel)))}), 400

    algo = data.get('algo_params', {}) if _is_admin() else {}

    # Algoritma yang dipilih pengguna. Default KMA (algoritma utama).
    algo_key = str(data.get('algorithm', DEFAULT_ALGORITHM)).lower()
    if algo_key not in ALGORITHMS:
        return jsonify({'error': 'Algoritma tidak dikenal: %s. Pilihan: %s'
                        % (algo_key, ', '.join(ALGORITHMS))}), 400

    def _f(key, default, cast=float):
        try:
            return cast(algo.get(key, default))
        except (TypeError, ValueError):
            return default

    job_id = str(uuid.uuid4())[:8]
    with _jobs_lock:
        jobs[job_id] = {
            'status': 'running', 'progress': 0, 'log': [],
            'result': None, 'error': None,
            'algorithm': algo_key,
            'algorithm_label': ALGORITHMS[algo_key][0],
            'start_time': datetime.now().isoformat(),
        }

    # Aturan tambahan aktif diambil SEKALI saat job dimulai (snapshot),
    # sehingga perubahan aturan di tengah proses tidak mengacaukan job.
    custom_rules = rules_store.active_rules()

    def run():
        try:
            # Kalibrasi normalisasi fitness, dipakai konsisten dalam job ini.
            calib = _calibrate(personnel, days, category, C, weights, shifts,
                               custom_rules)

            optimizer = _build_optimizer(
                algo_key, C, weights, shifts,
                _first_weekday(month), _f, days,
                calibration=calib, fitness_mode='gated',
                custom_rules=custom_rules)

            def cb(info):
                with _jobs_lock:
                    jobs[job_id]['progress'] = info['progress_pct']
                    jobs[job_id]['log'].append({
                        'iteration':    info['iteration'],
                        'best_fitness': info['best_fitness'],
                        'hard':         info.get('hard', 0),
                        'soft':         info.get('soft', 0),
                        'violations':   info['violations'],
                    })

            best_sol, convergence = optimizer.optimize(
                personnel=personnel, days=days,
                category=category, progress_callback=cb)

            stats = optimizer.get_statistics(best_sol)

            result = {
                'roster':        {},
                'algorithm':       algo_key,
                'algorithm_label': ALGORITHMS[algo_key][0],
                'algorithm_name':  optimizer.name,
                'elapsed':         round(getattr(optimizer, 'elapsed', 0.0), 2),
                'converged_at':    getattr(optimizer, 'converged_at', 0),
                'stats':         stats,
                'convergence':   convergence[-400:],
                'hard_history':  optimizer.hard_history[-400:],
                'iteration_log': optimizer.iteration_log[-150:],
                'shifts':        [s.to_dict() for s in best_sol.shifts()],
                'day_codes':     CODE_LABEL,
                'constraints':   {f.name: getattr(C, f.name)
                                  for f in C.__dataclass_fields__.values()},
                'month':         month,
                'custom_rules':  _custom_rule_labels(custom_rules),
            }
            for p in personnel:
                result['roster'][p.id] = {
                    'name':     p.name,
                    'sector':   p.sector,
                    'schedule': best_sol.roster[p.id],
                }

            with _jobs_lock:
                jobs[job_id]['status']   = 'completed'
                jobs[job_id]['progress'] = 100
                jobs[job_id]['result']   = result

        except Exception as e:
            with _jobs_lock:
                jobs[job_id]['status']    = 'error'
                jobs[job_id]['error']     = str(e)
                jobs[job_id]['traceback'] = traceback.format_exc()
            print('[ERROR] %s' % e)
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()
    return jsonify({'job_id': job_id, 'status': 'started'})


@app.route('/api/compare', methods=['POST'])
@admin_required
def api_compare():
    """
    Jalankan SELURUH algoritma pada data yang sama, lalu bandingkan.

    Keadilan perbandingan dijaga dengan cara yang sama seperti bench.py:
    dataset identik, jumlah iterasi identik, dan fungsi evaluasi identik.
    Perbedaan hasil murni berasal dari strategi pencarian tiap algoritma.

    Catatan metodologis: hasil di sini adalah SATU run per algoritma,
    cocok untuk melihat gambaran umum dan kurva konvergensi. Untuk data
    publikasi yang memerlukan uji signifikansi statistik (Wilcoxon),
    gunakan bench.py dengan banyak run.
    """
    data = request.json or {}

    category = data.get('category', 'high')
    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    C       = make_constraints(data.get('constraints'))
    weights = sanitize_weights(data.get('weights'))
    shifts  = build_shifts(category, data.get('shifts'), C)

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    sectors    = sorted({p.sector for p in personnel}) or ['TWR']
    min_needed = len(shifts) * C.min_controllers_per_shift * len(sectors)
    if len(personnel) < min_needed:
        return jsonify({'error': (
            'Butuh minimal %d personel untuk kategori %s '
            '(%d shift x %d min/shift x %d sektor). Saat ini: %d personel.'
            % (min_needed, category.upper(), len(shifts),
               C.min_controllers_per_shift, len(sectors), len(personnel)))}), 400

    algo = data.get('algo_params', {})

    def _f(key, default, cast=float):
        try:
            return cast(algo.get(key, default))
        except (TypeError, ValueError):
            return default

    # Algoritma yang dibandingkan. Default: keempatnya.
    keys = data.get('algorithms') or list(COMPARE_DEFAULT)
    keys = [k for k in keys if k in ALGORITHMS]
    if not keys:
        return jsonify({'error': 'Tidak ada algoritma valid dipilih'}), 400

    job_id = str(uuid.uuid4())[:8]
    with _jobs_lock:
        jobs[job_id] = {
            'status': 'running', 'progress': 0, 'log': [],
            'result': None, 'error': None,
            'mode': 'compare',
            'algorithms': keys,
            'start_time': datetime.now().isoformat(),
        }

    custom_rules = rules_store.active_rules()

    def run():
        try:
            comparisons = []
            first_weekday = _first_weekday(month)
            calib = _calibrate(personnel, days, category, C, weights, shifts,
                               custom_rules)

            for idx, key in enumerate(keys):
                label = ALGORITHMS[key][0]

                with _jobs_lock:
                    jobs[job_id]['log'].append({
                        'phase': 'start', 'algorithm': label,
                        'index': idx + 1, 'total': len(keys),
                    })

                # Kalibrasi SAMA untuk seluruh algoritma yang dibandingkan,
                # sehingga nilai fitness tetap sebanding antar algoritma.
                optimizer = _build_optimizer(
                    key, C, weights, shifts, first_weekday, _f, days,
                    calibration=calib, fitness_mode='gated',
                    custom_rules=custom_rules)

                # Progres tiap algoritma dipetakan ke porsinya sendiri pada
                # bilah progres global, sehingga bilah bergerak mulus dari
                # 0 sampai 100 sepanjang seluruh rangkaian.
                def cb(info, _idx=idx, _label=label):
                    share = 100.0 / len(keys)
                    with _jobs_lock:
                        jobs[job_id]['progress'] = round(
                            _idx * share + info['progress_pct'] * share / 100.0, 1)
                        jobs[job_id]['current'] = _label

                best_sol, convergence = optimizer.optimize(
                    personnel=personnel, days=days,
                    category=category, progress_callback=cb)

                stats = optimizer.get_statistics(best_sol)
                summary = stats['violation_summary']

                entry = {
                    'key':            key,
                    'label':          label,
                    'name':           optimizer.name,
                    'fitness':        stats['fitness'],
                    'fitness_pct':    stats['fitness_pct'],
                    'hard':           stats['hard_violations'],
                    'soft':           stats['soft_violations'],
                    'elapsed':        round(getattr(optimizer, 'elapsed', 0.0), 2),
                    'converged_at':   getattr(optimizer, 'converged_at', 0),
                    'iterations':     len(convergence),
                    'convergence':    [round(c, 6) for c in convergence],
                    'hard_detail':    {k: summary.get(k, 0)
                                       for k in optimizer.eval.HARD_KEYS},
                    'soft_detail':    {k: summary.get(k, 0)
                                       for k in optimizer.eval.SOFT_KEYS},
                    'max_hours':      stats['max_hours'],
                    'shift_distribution': stats['shift_distribution'],
                }

                # metrik khas tiap algoritma
                if key == 'vns' and hasattr(optimizer, 'vns_stats'):
                    entry['vns'] = optimizer.vns_stats()
                if key == 'nsga2' and hasattr(optimizer, 'pareto_front'):
                    entry['pareto_front'] = optimizer.pareto_front
                    entry['pareto_size']  = len(optimizer.pareto_front)

                # Roster tiap algoritma disimpan agar pengguna dapat
                # melihat jadwal nyata dari algoritma mana pun.
                entry['roster'] = {
                    p.id: {'name': p.name, 'sector': p.sector,
                           'schedule': best_sol.roster[p.id]}
                    for p in personnel
                }

                comparisons.append(entry)

                with _jobs_lock:
                    jobs[job_id]['log'].append({
                        'phase': 'done', 'algorithm': label,
                        'fitness': entry['fitness'],
                        'hard': entry['hard'], 'soft': entry['soft'],
                        'elapsed': entry['elapsed'],
                    })

            # Peringkat memakai kriteria lexicographic yang sama dengan
            # seluruh optimizer: hard dulu, lalu soft, baru fitness.
            ranked = sorted(comparisons,
                            key=lambda e: (e['hard'], e['soft'], -e['fitness']))
            for i, e in enumerate(ranked):
                e['rank'] = i + 1

            with _jobs_lock:
                jobs[job_id]['status']   = 'completed'
                jobs[job_id]['progress'] = 100
                jobs[job_id]['result']   = {
                    'mode':        'compare',
                    'comparisons': comparisons,
                    'best':        ranked[0]['key'],
                    'shifts':      [s.to_dict() for s in shifts],
                    'day_codes':   CODE_LABEL,
                    'month':       month,
                    'days':        days,
                    'category':    category,
                    'personnel_count': len(personnel),
                    'custom_rules': _custom_rule_labels(custom_rules),
                }

        except Exception as e:
            with _jobs_lock:
                jobs[job_id]['status']    = 'error'
                jobs[job_id]['error']     = str(e)
                jobs[job_id]['traceback'] = traceback.format_exc()
            print('[ERROR compare] %s' % e)
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()
    return jsonify({'job_id': job_id, 'status': 'started',
                    'algorithms': [ALGORITHMS[k][0] for k in keys]})


@app.route('/eksperimen')
@admin_required
def eksperimen():
    """Halaman eksperimen reklasifikasi constraint (terpisah dari halaman utama)."""
    return render_template('eksperimen.html')


@app.route('/api/scenarios')
@admin_required
def api_scenarios():
    """Daftar skenario reklasifikasi constraint yang tersedia."""
    return jsonify({'scenarios': all_scenarios()})


@app.route('/api/experiment', methods=['POST'])
@admin_required
def api_experiment():
    """
    Jalankan satu algoritma pada BEBERAPA skenario klasifikasi constraint.

    Tujuannya menjawab dua pertanyaan penelitian:
      - Apakah masalah ini masih punya solusi bila seluruh soft constraint
        dinaikkan menjadi hard?
      - Apakah kekurangan personel per shift (understaffed) dapat diatasi
        algoritma, atau memang batas kapasitas?

    Seluruh skenario dijalankan pada dataset, algoritma, dan jumlah iterasi
    yang sama, sehingga selisih hasil murni berasal dari perubahan
    klasifikasi constraint.
    """
    data = request.json or {}

    category = data.get('category', 'high')
    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    C       = make_constraints(data.get('constraints'))
    weights = sanitize_weights(data.get('weights'))
    shifts  = build_shifts(category, data.get('shifts'), C)

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    sectors    = sorted({p.sector for p in personnel}) or ['TWR']
    min_needed = len(shifts) * C.min_controllers_per_shift * len(sectors)
    if len(personnel) < min_needed:
        return jsonify({'error': (
            'Butuh minimal %d personel untuk kategori %s '
            '(%d shift x %d min/shift x %d sektor). Saat ini: %d personel.'
            % (min_needed, category.upper(), len(shifts),
               C.min_controllers_per_shift, len(sectors), len(personnel)))}), 400

    algo = data.get('algo_params', {})

    def _f(key, default, cast=float):
        try:
            return cast(algo.get(key, default))
        except (TypeError, ValueError):
            return default

    algo_key = str(data.get('algorithm', 'hsa')).lower()
    if algo_key not in ALGORITHMS:
        return jsonify({'error': 'Algoritma tidak dikenal: %s' % algo_key}), 400

    scen_keys = data.get('scenarios') or list(SCENARIOS.keys())
    scen_keys = [s for s in scen_keys if s in SCENARIOS]
    if not scen_keys:
        return jsonify({'error': 'Tidak ada skenario valid dipilih'}), 400

    job_id = str(uuid.uuid4())[:8]
    with _jobs_lock:
        jobs[job_id] = {
            'status': 'running', 'progress': 0, 'log': [],
            'result': None, 'error': None,
            'mode': 'experiment',
            'algorithm': algo_key,
            'scenarios': scen_keys,
            'start_time': datetime.now().isoformat(),
        }

    def run():
        try:
            runs = []
            first_weekday = _first_weekday(month)
            # Kalibrasi SAMA untuk seluruh skenario, sehingga perbedaan
            # fitness antar skenario murni berasal dari reklasifikasi
            # constraint, bukan dari skala normalisasi yang berbeda.
            calib = _calibrate(personnel, days, category, C, weights, shifts)

            for idx, scen in enumerate(scen_keys):
                info = scenario_info(scen)

                with _jobs_lock:
                    jobs[job_id]['log'].append({
                        'phase': 'start', 'scenario': info['name'],
                        'index': idx + 1, 'total': len(scen_keys),
                    })

                optimizer = _build_optimizer(
                    algo_key, C, weights, shifts, first_weekday, _f, days,
                    calibration=calib, fitness_mode='gated')

                # Inilah satu-satunya perbedaan antar skenario: klasifikasi
                # constraint pada evaluator. Algoritma, dataset, parameter,
                # dan jumlah iterasi semuanya identik.
                apply_scenario(optimizer, scen)

                def cb(pinfo, _idx=idx, _name=info['name']):
                    share = 100.0 / len(scen_keys)
                    with _jobs_lock:
                        jobs[job_id]['progress'] = round(
                            _idx * share + pinfo['progress_pct'] * share / 100.0, 1)
                        jobs[job_id]['current'] = _name

                best_sol, convergence = optimizer.optimize(
                    personnel=personnel, days=days,
                    category=category, progress_callback=cb)

                stats = optimizer.get_statistics(best_sol)
                summary = stats['violation_summary']
                ev = optimizer.eval

                hard = sum(summary.get(k, 0) for k in ev.HARD_KEYS)
                soft = sum(summary.get(k, 0) for k in ev.SOFT_KEYS)

                entry = {
                    'scenario':      scen,
                    'name':          info['name'],
                    'desc':          info['desc'],
                    'question':      info['question'],
                    'promoted':      info['promoted'],
                    'promoted_label':info['promoted_label'],
                    'n_hard_rules':  info['n_hard'],
                    'n_soft_rules':  info['n_soft'],
                    'fitness':       stats['fitness'],
                    'hard':          hard,
                    'soft':          soft,
                    'feasible':      hard == 0,
                    'elapsed':       round(getattr(optimizer, 'elapsed', 0.0), 2),
                    'converged_at':  getattr(optimizer, 'converged_at', 0),
                    'convergence':   [round(c, 6) for c in convergence],
                    'hard_detail':   {k: summary.get(k, 0) for k in ev.HARD_KEYS},
                    'soft_detail':   {k: summary.get(k, 0) for k in ev.SOFT_KEYS},
                    'max_hours':     stats['max_hours'],
                }

                # Rincian understaffed selalu disertakan karena menjadi
                # fokus salah satu pertanyaan penelitian.
                entry['understaffed'] = summary.get('understaffed', 0)
                entry['min_staffing'] = summary.get('min_staffing', 0)

                entry['roster'] = {
                    p.id: {'name': p.name, 'sector': p.sector,
                           'schedule': best_sol.roster[p.id]}
                    for p in personnel
                }

                runs.append(entry)

                with _jobs_lock:
                    jobs[job_id]['log'].append({
                        'phase': 'done', 'scenario': info['name'],
                        'fitness': entry['fitness'], 'hard': entry['hard'],
                        'soft': entry['soft'], 'feasible': entry['feasible'],
                        'elapsed': entry['elapsed'],
                    })

            with _jobs_lock:
                jobs[job_id]['status']   = 'completed'
                jobs[job_id]['progress'] = 100
                jobs[job_id]['result']   = {
                    'mode':        'experiment',
                    'algorithm':   algo_key,
                    'algorithm_label': ALGORITHMS[algo_key][0],
                    'runs':        runs,
                    'shifts':      [s.to_dict() for s in shifts],
                    'day_codes':   CODE_LABEL,
                    'month':       month,
                    'days':        days,
                    'category':    category,
                    'personnel_count': len(personnel),
                }

        except Exception as e:
            with _jobs_lock:
                jobs[job_id]['status']    = 'error'
                jobs[job_id]['error']     = str(e)
                jobs[job_id]['traceback'] = traceback.format_exc()
            print('[ERROR experiment] %s' % e)
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()
    return jsonify({'job_id': job_id, 'status': 'started',
                    'scenarios': [SCENARIOS[s]['name'] for s in scen_keys]})


@app.route('/api/job/<job_id>')
def api_job(job_id):
    with _jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({'error': 'Job tidak ditemukan'}), 404
        return jsonify({
            'status':   job['status'],
            'progress': job['progress'],
            'log':      job['log'][-20:],
            'result':   job['result'],
            'error':    job['error'],
            'mode':     job.get('mode', 'single'),
            'current':  job.get('current'),
        })


# ==================================================================
# ATURAN TAMBAHAN (TEKS BEBAS)
# ==================================================================

def _custom_rule_labels(custom_rules) -> Dict[str, Dict[str, Any]]:
    """Label tiap kunci pelanggaran 'custom:<id>' untuk ditampilkan di web."""
    return {'custom:%s' % r['id']: {'label': r.get('label', ''),
                                    'kind': r.get('kind'),
                                    'source_text': r.get('source_text', '')}
            for r in custom_rules or []}


@app.route('/api/rules')
def api_rules_list():
    """Daftar aturan tambahan. Dapat dilihat siapa pun (hanya-baca)."""
    return jsonify({
        'rules':      rules_store.list(),
        'templates':  TEMPLATES,
        'translator': translator_ready(),
    })


@app.route('/api/rules/translate', methods=['POST'])
@admin_required
def api_rules_translate():
    """
    Terjemahkan teks aturan menjadi aturan terstruktur lewat Claude API.
    Belum disimpan: hasilnya ditampilkan dulu untuk dikonfirmasi admin.

    Request JSON: { text, category, shifts: [...], personnel: [{id,name}] }
    """
    data = request.json or {}
    category = data.get('category', 'high')
    C = make_constraints(None)
    shifts = build_shifts(category, data.get('shifts'), C)
    context = {
        'category':  category,
        'shifts':    [s.to_dict() for s in shifts],
        'personnel': [{'id': str(p.get('id', '')), 'name': str(p.get('name', ''))}
                      for p in (data.get('personnel') or [])
                      if isinstance(p, dict)],
    }
    try:
        result = translate_rule(data.get('text', ''), context)
    except TranslatorError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:                     # jangan bocorkan traceback ke web
        traceback.print_exc()
        return jsonify({'error': 'Gagal menerjemahkan aturan: %s' % e}), 500
    return jsonify(result)


@app.route('/api/rules', methods=['POST'])
@admin_required
def api_rules_create():
    """
    Simpan aturan yang sudah dikonfirmasi admin.
    Request JSON: { text, interpretation, rules: [aturan terstruktur], active }
    Aturan divalidasi ulang di server sebelum disimpan.
    """
    data = request.json or {}
    text = str(data.get('text') or '').strip()
    if not text:
        return jsonify({'error': 'Teks aturan kosong'}), 400
    try:
        entry = rules_store.add(text, data.get('rules') or [],
                                interpretation=str(data.get('interpretation') or ''),
                                active=data.get('active', True),
                                created_by=os.environ.get('ADMIN_USERNAME', 'admin'))
    except RuleError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(entry), 201


@app.route('/api/rules/<rid>', methods=['PATCH'])
@admin_required
def api_rules_update(rid):
    """Aktifkan/nonaktifkan aturan, atau ganti hasil terjemahannya."""
    data = request.json or {}
    changes = {k: data[k] for k in ('active', 'text', 'interpretation', 'rules')
               if k in data}
    try:
        entry = rules_store.update(rid, **changes)
    except RuleError as e:
        return jsonify({'error': str(e)}), 400
    if entry is None:
        return jsonify({'error': 'Aturan tidak ditemukan'}), 404
    return jsonify(entry)


@app.route('/api/rules/<rid>', methods=['DELETE'])
@admin_required
def api_rules_delete(rid):
    if not rules_store.delete(rid):
        return jsonify({'error': 'Aturan tidak ditemukan'}), 404
    return jsonify({'deleted': rid})


@app.route('/api/demo')
def api_demo():
    """
    Data demo. Untuk HIGH dibuat menyerupai JATSC dengan rating TWR,
    lengkap dengan cuti yang sudah ditetapkan sebelum roster dibuat.

    Parameter opsional ?preset=<nama> memakai sektor dari LOCATION_PRESETS
    (mis. 'jatsc_twr_app' untuk skenario TWR + APP).
    """
    import random as rnd

    category = request.args.get('category', 'high')
    days     = max(7, min(31, int(request.args.get('days', 30))))
    preset   = LOCATION_PRESETS.get(request.args.get('preset', ''), None)

    # Jumlah personel dapat diminta secara eksplisit lewat ?n=.
    # Bila tidak diberikan, jumlahnya dihitung dari konfigurasi staffing.
    try:
        want_total = int(request.args.get('n', 0))
    except (TypeError, ValueError):
        want_total = 0

    C        = ATCConstraints()
    shifts   = build_shifts(category, None, C)
    # Implementasi tahap ini: rating/sektor TWR saja. Multi-sektor tetap
    # didukung mesin - aktifkan lewat ?preset=jatsc_twr_app bila diperlukan.
    sectors  = (preset or {}).get('sectors') or ['TWR']

    # Sediakan personel cukup longgar di atas minimum
    per_sector = len(shifts) * max(C.target_controllers_per_shift,
                                   C.min_controllers_per_shift) + len(shifts) * 2

    if want_total > 0:
        # Jumlah yang diminta dibagi rata antar sektor. Pembagian tidak
        # selalu bulat, sehingga sisa dibagikan ke sektor-sektor pertama
        # agar totalnya tepat sama dengan yang diminta.
        n_sec = max(1, len(sectors))
        base, extra = divmod(want_total, n_sec)
        per_sector_list = [base + (1 if i < extra else 0)
                           for i in range(n_sec)]
    else:
        per_sector_list = [per_sector] * len(sectors)

    rnd.seed(42)

    first = ["Budi", "Dewi", "Eko", "Fitri", "Guntur", "Hana", "Irwan", "Joko",
             "Kartini", "Lukman", "Maya", "Nanda", "Oktavia", "Purnomo", "Qori",
             "Rini", "Surya", "Tini", "Usman", "Vina", "Wahyu", "Xena", "Yoga",
             "Zara", "Agus", "Bella", "Candra", "Dian", "Edi", "Fanny",
             "Gilang", "Hesti", "Ivan", "Julia", "Kevin", "Lina", "Mira",
             "Niko", "Ora", "Putu", "Qila", "Rizky", "Sinta", "Taufan", "Umi"]
    last = ["Santoso", "Rahayu", "Prasetyo", "Handayani", "Wibowo", "Pertiwi",
            "Kusuma", "Susilo", "Lestari", "Hakim", "Sari", "Putra", "Nugroho",
            "Wijaya", "Firmansyah", "Hidayat", "Atmaja", "Effendi", "Marlina"]

    personnel = []
    idx = 0
    for si, sec in enumerate(sectors):
        for _ in range(per_sector_list[si]):
            idx += 1
            # Cuti sudah ditetapkan SEBELUM roster dibuat, minimal 2 hari
            leave, permit, training = [], [], []
            if rnd.random() < 0.35:
                start = rnd.randint(1, max(1, days - 3))
                leave = list(range(start, min(days, start + rnd.randint(2, 5)) + 1))
            if rnd.random() < 0.15:
                permit = [rnd.randint(1, days)]
            if rnd.random() < 0.12:
                start = rnd.randint(1, max(1, days - 2))
                training = list(range(start, min(days, start + 2) + 1))

            busy = set(leave) | set(permit) | set(training)
            permit   = [d for d in permit if d not in set(leave)]
            training = [d for d in training if d not in set(leave) | set(permit)]

            personnel.append({
                'id':            '%s%02d' % (sec, idx),
                'name':          '%s %s' % (rnd.choice(first), rnd.choice(last)),
                'ratings':       [sec],
                'sector':        sec,
                'leave_days':    leave,
                'permit_days':   permit,
                'training_days': training,
                'sick_days':     [],
            })

    return jsonify({'personnel': personnel, 'category': category,
                    'days': days, 'sectors': sectors})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000, threaded=True)
