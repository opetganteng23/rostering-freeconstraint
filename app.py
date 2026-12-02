"""
AILO Rostering - Flask Web Application
Harmony Search Algorithm (HSA)
Penjadwalan shift kerja umum (awalnya dari studi Fatigue Management)

Seluruh nilai constraint dikirim dari web (lihat /api/constraints/schema),
sehingga perubahan angka tidak memerlukan perubahan kode.
"""

from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import threading
import time
import uuid
from datetime import datetime, date
import sys, os, traceback
import functools
import hmac
from werkzeug.security import check_password_hash
from typing import Dict, List, Any
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

from core import storage
from core.config import (
    CONSTRAINT_SCHEMA, WEIGHT_SCHEMA, SHIFT_SCHEMA,
    default_constraint_values, default_weight_values, sanitize_weights,
)
from core.constraints import (
    RosterConstraints, Personnel, make_constraints, build_shifts, CODE_LABEL,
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
from core.rule_translator import (translate_rule, translate_pattern, translate_constraints,
                                  TranslatorError,
                                  is_configured as translator_ready)
from core.roster_archive import RosterArchive, valid_month
from core.patterns import PatternStore, PatternError, PARAMS as PATTERN_PARAMS, pattern_params
from core.accounts import (
    UserStore, AccountError, public_user, ROLE_LABEL, RESET_TTL_HOURS,
    smtp_configured, send_reset_email,
)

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


# Aturan bawaan yang khusus untuk tim dengan rotasi posisi di dalam shift.
# Nonaktif bawaan; admin dapat menyalakannya dari panel Aturan bawaan.
DEFAULT_OFF_RULES = ('tip_feasible',)


class BuiltinRulesStore:
    """
    Pengaturan admin untuk aturan bawaan (WEIGHT_SCHEMA): aturan mana yang
    dinonaktifkan, dan apakah panel aturan bawaan disembunyikan. Disimpan
    di builtin_rules.json agar berlaku untuk semua pengguna dan semua job.
    """

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> Dict[str, Any]:
        data = storage.load('builtin_rules', self.path) or {}
        valid = {w['field'] for w in WEIGHT_SCHEMA}
        disabled = [k for k in data.get('disabled', []) if k in valid]
        # Aturan opsional (mis. rotasi tugas aktif) nonaktif sampai admin
        # menyalakannya. Diterapkan sekali, juga untuk file lama.
        if not data.get('defaults_v2'):
            disabled = sorted(set(disabled) | set(DEFAULT_OFF_RULES))
        return {'disabled': disabled, 'hidden': bool(data.get('hidden', False))}

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return self._read()

    def disabled_keys(self) -> List[str]:
        return self.get()['disabled']

    def update(self, disabled=None, hidden=None) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            if disabled is not None:
                valid = {w['field'] for w in WEIGHT_SCHEMA}
                data['disabled'] = sorted({str(k) for k in disabled} & valid)
            if hidden is not None:
                data['hidden'] = bool(hidden)
            data['defaults_v2'] = True
            storage.save('builtin_rules', self.path, data)
            return data


BUILTIN_FILE = os.environ.get('BUILTIN_RULES_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'builtin_rules.json')
builtin_store = BuiltinRulesStore(BUILTIN_FILE)

PATTERNS_FILE = os.environ.get('PATTERNS_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'patterns.json')
pattern_store = PatternStore(PATTERNS_FILE)

# Arsip roster per bulan (lihat core/roster_archive.py)
ROSTER_DIR = os.environ.get('ROSTER_DIR') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'rosters')
roster_archive = RosterArchive(ROSTER_DIR)
_jobs_lock = threading.Lock()


# ==================================================================
# AKUN & AUTENTIKASI
# ==================================================================
# Akun disimpan di users.json (lihat core/accounts.py). Tidak ada
# registrasi publik: admin membuat akun dari halaman Kelola Pengguna.
# Admin pertama dibuat otomatis dari ADMIN_USERNAME / ADMIN_PASSWORD.

USERS_FILE = os.environ.get('USERS_FILE') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'users.json')
user_store = UserStore(USERS_FILE)
user_store.ensure_bootstrap_admin(os.environ.get('ADMIN_USERNAME', ''),
                                  os.environ.get('ADMIN_PASSWORD', ''))

app.config.update(SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_HTTPONLY=True)

# Pembatasan percobaan login sederhana (per username + IP), di memori.
_login_fail: Dict[str, List[float]] = {}
_LOGIN_MAX_FAIL, _LOGIN_WINDOW = 5, 300


def _login_blocked(key: str) -> bool:
    now = time.time()
    hits = [t for t in _login_fail.get(key, []) if now - t < _LOGIN_WINDOW]
    _login_fail[key] = hits
    return len(hits) >= _LOGIN_MAX_FAIL


def current_user():
    """Pengguna yang sedang login (dibaca ulang tiap request agar akun yang
    dinonaktifkan admin langsung kehilangan akses)."""
    uid = session.get('uid')
    if not uid:
        return None
    u = user_store.get(uid)
    if not u or not u.get('active'):
        session.clear()
        return None
    return u


def _is_admin():
    u = current_user()
    return bool(u and u.get('role') == 'admin')


def _admin_password_configured():
    return bool(user_store.list_users())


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
                return redirect(url_for('app_page', admin_required='1'))
            return _admin_required_json()
        return view(*args, **kwargs)
    return wrapped


# Halaman & API yang boleh diakses tanpa login
_PUBLIC_PATHS = ('/', '/login', '/forgot-password', '/api/auth/login',
                 '/api/auth/forgot', '/api/auth/reset', '/favicon.ico',
                 '/api/health', '/api/auth/config', '/api/auth/reset-info')
_PUBLIC_PREFIXES = ('/static/', '/reset-password/')


@app.before_request
def _require_login():
    path = request.path
    if path in _PUBLIC_PATHS or path.startswith(_PUBLIC_PREFIXES):
        return None
    if current_user():
        return None
    if path.startswith('/api/') or path.startswith('/admin/'):
        return jsonify({'error': 'Silakan login terlebih dahulu.',
                        'login_required': True}), 401
    return redirect(url_for('login_page', next=path))


@app.context_processor
def _inject_user():
    u = current_user()
    return {'me': public_user(u) if u else None,
            'role_label': ROLE_LABEL}


def _reset_link(token: str) -> str:
    """Link reset password. Bila frontend dilayani dari Vercel, isi
    ROSTER_PUBLIC_URL (mis. https://nama-proyek.vercel.app) agar link di email
    mengarah ke situs publik, bukan ke alamat tunnel backend."""
    base = os.environ.get('ROSTER_PUBLIC_URL', '').strip().rstrip('/')
    if base:
        return '%s/reset-password/%s' % (base, token)
    return url_for('reset_page', token=token, _external=True)


def _safe_next(target: str) -> str:
    """Hanya izinkan redirect ke path lokal."""
    if target and target.startswith('/') and not target.startswith('//'):
        return target
    return url_for('app_page')


@app.route('/admin/status')
def admin_status():
    u = current_user()
    return jsonify({
        'authenticated': _is_admin(),
        'configured': True,
        'user': public_user(u) if u else None,
    })


@app.route('/admin/logout', methods=['POST'])
@app.route('/api/auth/logout', methods=['POST'])
def admin_logout():
    session.clear()
    return jsonify({'authenticated': False})


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.json or {}
    login = str(data.get('login') or data.get('username') or '').strip()
    password = str(data.get('password') or '')
    key = '%s|%s' % (login.lower(), request.remote_addr)
    if _login_blocked(key):
        return jsonify({'error': 'Terlalu banyak percobaan. Coba lagi dalam 5 menit.'}), 429
    u = user_store.authenticate(login, password)
    if not u:
        _login_fail.setdefault(key, []).append(time.time())
        return jsonify({'error': 'Username/email atau password salah.'}), 401
    _login_fail.pop(key, None)
    session.clear()
    session['uid'] = u['id']
    session.permanent = bool(data.get('remember'))
    return jsonify({'user': public_user(u),
                    'next': _safe_next(str(data.get('next') or ''))})


@app.route('/api/auth/me')
def api_me():
    return jsonify({'user': public_user(current_user()),
                    'role_label': ROLE_LABEL})


@app.route('/api/health')
def api_health():
    """Dipakai frontend (Vercel) dan skrip status untuk mengecek backend di PC."""
    return jsonify({'status': 'ok', 'app': 'ailo-rostering',
                    'time': datetime.now().isoformat(timespec='seconds')})


@app.route('/api/auth/config')
def api_auth_config():
    """Info publik untuk halaman lupa password (tanpa data sensitif)."""
    return jsonify({'smtp': smtp_configured()})


@app.route('/api/auth/reset-info')
def api_reset_info():
    """Cek apakah token reset masih berlaku (untuk halaman reset statis)."""
    u = user_store.token_user(str(request.args.get('token', '')))
    return jsonify({'valid': bool(u), 'username': (u or {}).get('username', '')})


@app.route('/api/auth/forgot', methods=['POST'])
def api_forgot():
    """
    Lupa password. Jawaban SELALU sama agar tidak membocorkan akun mana
    yang terdaftar. Bila SMTP siap dan pengguna punya email, link dikirim
    lewat email; selain itu permintaan diteruskan ke admin.
    """
    data = request.json or {}
    login = str(data.get('login') or '').strip()
    u = user_store.find(login)
    if u and u.get('active'):
        sent = False
        if smtp_configured() and u.get('email'):
            token = user_store.create_reset_token(u['id'])
            link = _reset_link(token)
            sent, err = send_reset_email(u['email'], u.get('name') or u['username'], link)
            if not sent:
                print('[WARN] email reset gagal untuk %s: %s' % (u['username'], err))
        if not sent:
            user_store.add_reset_request(u['id'])
    return jsonify({
        'ok': True,
        'channel': 'email' if smtp_configured() else 'admin',
        'message': ('Bila akun ditemukan, link reset dikirim ke email terdaftar. '
                    'Bila email tidak masuk, admin akan membantu mengatur ulang password kamu.'
                    if smtp_configured() else
                    'Permintaan diteruskan ke admin. Admin akan mengirimkan link '
                    'untuk membuat password baru.'),
    })


@app.route('/api/auth/reset', methods=['POST'])
def api_reset():
    data = request.json or {}
    try:
        u = user_store.reset_with_token(str(data.get('token') or ''),
                                        str(data.get('password') or ''))
    except AccountError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'ok': True, 'username': u['username']})


# -- Kelola pengguna (admin) ------------------------------------------

@app.route('/api/users')
@admin_required
def api_users():
    return jsonify({'users': user_store.list_users(),
                    'requests': user_store.pending_requests(),
                    'smtp': smtp_configured(),
                    'me': current_user()['id']})


@app.route('/api/users', methods=['POST'])
@admin_required
def api_users_create():
    d = request.json or {}
    try:
        u = user_store.create(d.get('username'), d.get('name'), d.get('email'),
                              d.get('role', 'user'), d.get('password'))
    except AccountError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(u), 201


@app.route('/api/users/<uid>', methods=['PATCH'])
@admin_required
def api_users_update(uid):
    d = request.json or {}
    changes = {k: d.get(k) for k in ('name', 'email', 'role', 'active', 'password') if k in d}
    me = current_user()
    # Mengganti password sendiri wajib membuktikan password saat ini, agar sesi
    # yang tertinggal terbuka tidak bisa dipakai mengambil alih akun.
    if changes.get('password') and uid == me['id']:
        if not check_password_hash(me['password_hash'], str(d.get('current_password') or '')):
            return jsonify({'error': 'Password saat ini salah.'}), 400
    try:
        u = user_store.update(uid, current_user()['id'], **changes)
    except AccountError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(u)


@app.route('/api/users/<uid>', methods=['DELETE'])
@admin_required
def api_users_delete(uid):
    try:
        user_store.delete(uid, current_user()['id'])
    except AccountError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'deleted': uid})


@app.route('/api/users/<uid>/reset-link', methods=['POST'])
@admin_required
def api_users_reset_link(uid):
    """Buat link reset sekali pakai. Admin menyalin link untuk dikirim ke
    pengguna; bila SMTP siap dan pengguna punya email, bisa langsung dikirim."""
    d = request.json or {}
    u = user_store.get(uid)
    if not u:
        return jsonify({'error': 'Pengguna tidak ditemukan.'}), 404
    token = user_store.create_reset_token(uid)
    link = _reset_link(token)
    emailed = False
    if d.get('send_email') and smtp_configured() and u.get('email'):
        emailed, err = send_reset_email(u['email'], u.get('name') or u['username'], link)
        if not emailed:
            return jsonify({'link': link, 'emailed': False,
                            'error': 'Email gagal dikirim: %s' % err})
    return jsonify({'link': link, 'emailed': emailed,
                    'expires_hours': RESET_TTL_HOURS})


@app.route('/api/reset-requests/<rid>', methods=['DELETE'])
@admin_required
def api_reset_request_dismiss(rid):
    user_store.dismiss_request(rid)
    return jsonify({'dismissed': rid})


# -- Halaman ----------------------------------------------------------

@app.route('/login')
def login_page():
    if current_user():
        return redirect(_safe_next(request.args.get('next', '')))
    return render_template('login.html', next=request.args.get('next', ''))


@app.route('/logout')
def logout_page():
    session.clear()
    return redirect(url_for('login_page'))


@app.route('/forgot-password')
def forgot_page():
    return render_template('forgot.html', smtp=smtp_configured())


@app.route('/reset-password/<token>')
def reset_page(token):
    u = user_store.token_user(token)
    return render_template('reset.html', token=token, valid=bool(u),
                           username=(u or {}).get('username', ''))


@app.route('/users')
@admin_required
def users_page():
    return render_template('users.html')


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


def _build_personnel(personnel_data, category: str, days: int) -> List[Personnel]:
    out = []
    for i, p in enumerate(personnel_data):
        out.append(Personnel(
            id            = str(p.get('id') or 'P%02d' % (i + 1)),
            name          = str(p.get('name') or 'Personel %d' % (i + 1)),
            category      = category,
            ratings       = [str(r) for r in (p.get('ratings') or [])],
            sector        = str(p.get('sector') or 'UMUM'),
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
def landing():
    """Landing page publik."""
    return render_template('landing.html', me=public_user(current_user()) if current_user() else None)


@app.route('/app')
def app_page():
    """Aplikasi penjadwalan (wajib login)."""
    return render_template('index.html')


@app.route('/api/constraints/schema')
def api_constraint_schema():
    """
    Skema lengkap constraint + bobot + shift cadangan + parameter pola kerja.
    Web membangun form pengaturan secara otomatis dari sini, sehingga
    menambah constraint cukup dilakukan di core/config.py.
    """
    return jsonify({
        'constraints': CONSTRAINT_SCHEMA,
        'weights':     WEIGHT_SCHEMA,
        'shifts':      SHIFT_SCHEMA,
        'pattern_params': PATTERN_PARAMS,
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
    """Nilai bawaan constraint."""
    return jsonify(default_constraint_values())


def _run_config(data, admin: bool):
    """
    Tentukan profil, constraint, bobot, dan shift untuk satu job.

    Sumber utama adalah pola kerja yang dipilih (data.pattern). Admin boleh
    menimpa nilai constraint, bobot, dan jam shift dari panel lanjutan;
    pengguna biasa selalu memakai nilai pola agar request manual tidak
    dapat melewati UI.
    """
    pattern = pattern_store.resolve(str(data.get('pattern') or ''))
    category = pattern['base']
    values = dict(pattern.get('values') or {})
    if admin and isinstance(data.get('constraints'), dict):
        values.update(data['constraints'])
    C = make_constraints(values)
    weights = sanitize_weights(data.get('weights') if admin else None)
    shift_payload = data.get('shifts') if admin and data.get('shifts') else pattern['shifts']
    shifts = build_shifts(category, shift_payload, C)
    return pattern, category, C, weights, shifts


def _staffing_error(personnel, shifts, C, pattern):
    teams = sorted({p.sector for p in personnel}) or ['UMUM']
    need = len(shifts) * C.min_controllers_per_shift * len(teams)
    if len(personnel) >= need:
        return None
    team_txt = ' x %d tim' % len(teams) if len(teams) > 1 else ''
    return ('Butuh minimal %d personel untuk pola "%s" (%d shift x %d orang per shift%s). '
            'Saat ini: %d personel.' % (need, pattern['name'], len(shifts),
                                        C.min_controllers_per_shift, team_txt, len(personnel)))


def _calibrate(personnel, days, category, C, weights, shifts, custom_rules=None,
               disabled_keys=None):
    """
    Hitung skala normalisasi bersama untuk satu permintaan.

    Dipanggil sekali per job, lalu dibagikan ke seluruh algoritma yang
    dijalankan dalam job itu - syarat agar fitness tetap sebanding.
    """
    try:
        return calibrate_normalization(personnel, days, category, C=C,
                                       weights=weights, samples=8,
                                       shifts=shifts, custom_rules=custom_rules,
                                       disabled_keys=disabled_keys)
    except Exception as e:
        print('[WARN] kalibrasi gagal (%s); memakai estimasi analitis.' % e)
        return None


def _build_optimizer(algo_key, C, weights, shifts, first_weekday, _f, days,
                     calibration=None, fitness_mode='paper', custom_rules=None,
                     disabled_keys=None):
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
        disabled_keys = disabled_keys,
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
      pattern     : id pola kerja (lihat /api/patterns)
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

    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    pattern, category, C, weights, shifts = _run_config(data, _is_admin())

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    err = _staffing_error(personnel, shifts, C, pattern)
    if err:
        return jsonify({'error': err}), 400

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
    disabled_keys = builtin_store.disabled_keys()
    me = current_user() or {}
    saved_by = me.get('name') or me.get('username') or ''
    raw_personnel = data.get('personnel', [])

    def run():
        try:
            # Kalibrasi normalisasi fitness, dipakai konsisten dalam job ini.
            calib = _calibrate(personnel, days, category, C, weights, shifts,
                               custom_rules, disabled_keys)

            optimizer = _build_optimizer(
                algo_key, C, weights, shifts,
                _first_weekday(month), _f, days,
                calibration=calib, fitness_mode='gated',
                custom_rules=custom_rules, disabled_keys=disabled_keys)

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
            stats['pattern_name'] = pattern['name']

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

            # Simpan ke arsip bulan periodenya. Gagal simpan tidak
            # menggagalkan job; pengguna tetap menerima hasilnya.
            if valid_month(month):
                try:
                    info = roster_archive.save(month, result, saved_by,
                                               raw_personnel, pattern.get('id', ''))
                    result['archive'] = {'month': month, 'id': info['id'],
                                         'saved_at': info['saved_at']}
                except Exception as e:
                    print('[WARN] roster tidak tersimpan ke arsip: %s' % e)
                    result['archive_error'] = str(e)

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


# ------------------------------------------------------------------
# ARSIP ROSTER PER BULAN
# ------------------------------------------------------------------
@app.route('/api/rosters')
def api_rosters():
    """Daftar bulan yang punya roster tersimpan, terbaru dulu."""
    return jsonify({'months': roster_archive.months()})


@app.route('/api/rosters/<month>')
def api_roster_get(month):
    if not valid_month(month):
        return jsonify({'error': 'Format bulan harus YYYY-MM.'}), 400
    entry = roster_archive.get(month, request.args.get('version') or None)
    if not entry:
        return jsonify({'error': 'Belum ada roster tersimpan untuk bulan ini.'}), 404
    out = dict(entry['result'])
    out['archive'] = {'month': month, 'id': entry['id'], 'saved_at': entry.get('saved_at'),
                      'saved_by': entry.get('saved_by', '')}
    return jsonify({'result': out, 'personnel': entry.get('personnel', []),
                    'pattern_id': entry.get('pattern_id', '')})


@app.route('/api/rosters/<month>/<version>', methods=['DELETE'])
@admin_required
def api_roster_delete(month, version):
    if not roster_archive.delete(month, version):
        return jsonify({'error': 'Roster tidak ditemukan.'}), 404
    return jsonify({'ok': True})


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

    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    pattern, category, C, weights, shifts = _run_config(data, True)

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    err = _staffing_error(personnel, shifts, C, pattern)
    if err:
        return jsonify({'error': err}), 400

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
    disabled_keys = builtin_store.disabled_keys()

    def run():
        try:
            comparisons = []
            first_weekday = _first_weekday(month)
            calib = _calibrate(personnel, days, category, C, weights, shifts,
                               custom_rules, disabled_keys)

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
                    custom_rules=custom_rules, disabled_keys=disabled_keys)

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
                    'pattern_name': pattern['name'],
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

    days     = max(7, min(31, int(data.get('days', 30))))
    month    = data.get('month', '2026-04')

    pattern, category, C, weights, shifts = _run_config(data, True)

    personnel = _build_personnel(data.get('personnel', []), category, days)
    if not personnel:
        return jsonify({'error': 'Tidak ada personel'}), 400

    err = _staffing_error(personnel, shifts, C, pattern)
    if err:
        return jsonify({'error': err}), 400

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
                    'pattern_name': pattern['name'],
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


@app.route('/api/constraints/translate', methods=['POST'])
@admin_required
def api_constraints_translate():
    """
    Petakan kalimat admin ke perubahan angka di panel "Nilai constraint".
    Tidak menyimpan apa pun: web menampilkan usulan perubahan dulu, dan
    angka baru dipakai setelah admin menekan Terapkan.

    Request JSON: { text, pattern, constraints: {field: nilai di panel} }
    """
    data = request.json or {}
    pattern, category, C, _w, _s = _run_config(data, True)
    specs = [c for c in CONSTRAINT_SCHEMA
             if not c.get('applies') or category in c['applies']]
    values = {c['field']: getattr(C, c['field'], c['default']) for c in specs}
    try:
        result = translate_constraints(data.get('text', ''), specs, values, pattern['name'])
    except TranslatorError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:                     # jangan bocorkan traceback ke web
        traceback.print_exc()
        return jsonify({'error': 'Gagal memproses kalimat: %s' % e}), 500
    return jsonify(result)


@app.route('/api/rules/translate', methods=['POST'])
@admin_required
def api_rules_translate():
    """
    Terjemahkan teks aturan menjadi aturan terstruktur lewat Claude API.
    Belum disimpan: hasilnya ditampilkan dulu untuk dikonfirmasi admin.

    Request JSON: { text, pattern, shifts: [...], personnel: [{id,name}] }
    """
    data = request.json or {}
    pattern, category, C, _w, shifts = _run_config(data, True)
    context = {
        'pattern':   pattern['name'],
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



# -- Pola kerja (preset) ---------------------------------------------

def _pattern_out(p):
    return dict(p, params=pattern_params(p))


@app.route('/api/patterns')
def api_patterns():
    """Daftar pola kerja. Semua pengguna yang login dapat memilihnya."""
    return jsonify({'patterns': [_pattern_out(p) for p in pattern_store.list()],
                    'params': PATTERN_PARAMS,
                    'translator': translator_ready()})


@app.route('/api/patterns', methods=['POST'])
@admin_required
def api_patterns_create():
    try:
        p = pattern_store.create(request.get_json(silent=True) or {})
    except PatternError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(_pattern_out(p)), 201


@app.route('/api/patterns/<pid>', methods=['PUT'])
@admin_required
def api_patterns_update(pid):
    try:
        p = pattern_store.update(pid, request.get_json(silent=True) or {})
    except PatternError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(_pattern_out(p))


@app.route('/api/patterns/<pid>', methods=['DELETE'])
@admin_required
def api_patterns_delete(pid):
    try:
        pattern_store.delete(pid)
    except PatternError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'deleted': pid})


@app.route('/api/patterns/translate', methods=['POST'])
@admin_required
def api_patterns_translate():
    """Ubah penjelasan pola kerja (kalimat biasa) menjadi pola terstruktur.
    Belum disimpan: admin memeriksa dan mengubahnya dulu."""
    data = request.get_json(silent=True) or {}
    try:
        result = translate_pattern(data.get('text', ''))
    except TranslatorError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': 'Gagal memproses pola: %s' % e}), 500
    if result.get('pattern'):
        result['pattern'] = _pattern_out(result['pattern'])
    return jsonify(result)


@app.route('/api/builtin-rules')
def api_builtin_rules():
    """Daftar aturan bawaan beserta status aktif dan status sembunyi."""
    st = builtin_store.get()
    off = set(st['disabled'])
    return jsonify({
        'hidden': st['hidden'],
        'rules': [{'key': w['field'], 'label': w['label'], 'kind': w['kind'],
                   'active': w['field'] not in off} for w in WEIGHT_SCHEMA],
    })


@app.route('/api/builtin-rules', methods=['PUT'])
@admin_required
def api_builtin_rules_update():
    data = request.get_json(silent=True) or {}
    disabled = data.get('disabled')
    if disabled is not None and not isinstance(disabled, list):
        return jsonify({'error': 'Format daftar aturan tidak valid.'}), 400
    builtin_store.update(disabled=disabled, hidden=data.get('hidden'))
    return api_builtin_rules()


@app.route('/api/demo')
def api_demo():
    """
    Data demo personel untuk pola kerja terpilih (?pattern=<id>), lengkap
    dengan cuti yang sudah ditetapkan sebelum roster dibuat.
    Jumlah personel dapat diminta lewat ?n=, bila tidak dihitung dari
    kebutuhan personel pola tersebut.
    """
    import random as rnd

    days = max(7, min(31, int(request.args.get('days', 30))))
    pattern, category, C, _w, shifts = _run_config(
        {'pattern': request.args.get('pattern', '')}, False)
    try:
        want_total = int(request.args.get('n', 0))
    except (TypeError, ValueError):
        want_total = 0

    sectors = ['UMUM']
    per_sector = len(shifts) * max(C.target_controllers_per_shift,
                                   C.min_controllers_per_shift) + len(shifts) * 2
    per_sector_list = [want_total if want_total > 0 else per_sector]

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
                'id':            'P%02d' % idx,
                'name':          '%s %s' % (rnd.choice(first), rnd.choice(last)),
                'ratings':       [],
                'sector':        sec,
                'leave_days':    leave,
                'permit_days':   permit,
                'training_days': training,
                'sick_days':     [],
            })

    return jsonify({'personnel': personnel, 'pattern': pattern['id'],
                    'days': days})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000, threaded=True)
