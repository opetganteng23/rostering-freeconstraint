"""
Definisi TUNGGAL seluruh parameter constraint rostering shift kerja.

Semua angka constraint hidup di sini sebagai metadata (bukan tersebar di
kodingan). Web UI membaca /api/constraints/schema untuk membangun form
secara otomatis, lalu mengirim balik nilai yang diubah user pada
/api/optimize. Menambah constraint baru = menambah satu entri di
CONSTRAINT_SCHEMA, tanpa menyentuh HTML.

Nilai bawaan di sini adalah batas umum manajemen kelelahan kerja shift.
Nilai yang benar-benar dipakai berasal dari pola kerja yang dipilih
(core/patterns.py) dan dapat diubah admin dari web.

Kolom bersufiks _high / _medium / _low / _low_medium hanya berlaku untuk
profil internal pola tersebut (lihat 'applies').
"""

from typing import Dict, List, Any


# ==================================================================
# SCHEMA CONSTRAINT
# ------------------------------------------------------------------
# field    : nama atribut di RosterConstraints
# label    : teks yang muncul di web
# unit     : satuan (jam / hari / orang / %)
# default  : nilai bawaan umum
# min,max  : batas input di web (pagar keamanan)
# step     : increment input number
# kind     : 'hard' | 'soft'
# ref      : penjelasan singkat (ditampilkan sebagai tooltip)
# applies  : profil pola yang memakai kolom ini (tidak ada = semua)
# group    : pengelompokan panel di web
# ==================================================================

CONSTRAINT_SCHEMA: List[Dict[str, Any]] = [

    # -- GROUP: Jam kerja shift ------------------------------------
    dict(field='max_shift_high', label='Durasi shift maksimal', unit='jam',
         default=8, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='Batas lama satu shift kerja', applies=['high']),
    dict(field='max_shift_medium', label='Durasi shift maksimal', unit='jam',
         default=9, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='Batas lama satu shift kerja', applies=['medium']),
    dict(field='max_shift_low', label='Durasi shift maksimal', unit='jam',
         default=12, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='Batas lama satu shift kerja', applies=['low']),
    dict(field='max_shift_night', label='Durasi shift malam maksimal', unit='jam',
         default=10, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='Shift malam dibatasi lebih pendek untuk mengurangi kelelahan'),

    # -- GROUP: Hari kerja berturut-turut --------------------------
    dict(field='max_consecutive_high', label='Hari kerja berturut maksimal', unit='hari',
         default=5, min=3, max=7, step=1, kind='hard', group='Hari Kerja Berturut',
         ref='Jumlah hari kerja berturut-turut sebelum wajib libur', applies=['high']),
    dict(field='max_consecutive_low_medium', label='Hari kerja berturut maksimal', unit='hari',
         default=6, min=3, max=7, step=1, kind='hard', group='Hari Kerja Berturut',
         ref='Jumlah hari kerja berturut-turut sebelum wajib libur', applies=['medium', 'low']),
    dict(field='min_rest_after_5_days', label='Libur minimal setelah blok kerja pendek', unit='jam',
         default=48, min=24, max=96, step=6, kind='hard', group='Hari Kerja Berturut',
         ref='Lama libur setelah blok kerja kurang dari 6 hari'),
    dict(field='min_rest_after_6_days', label='Libur minimal setelah blok kerja panjang', unit='jam',
         default=60, min=24, max=120, step=6, kind='hard', group='Hari Kerja Berturut',
         ref='Lama libur setelah blok kerja 6 hari atau lebih'),

    # -- GROUP: Jeda & jam mingguan --------------------------------
    dict(field='min_rest_between_shifts', label='Jeda antar shift minimal', unit='jam',
         default=11, min=8, max=24, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='Waktu istirahat dari akhir satu shift ke awal shift berikutnya'),
    dict(field='max_weekly_hours_high', label='Jam kerja per minggu maksimal', unit='jam',
         default=40, min=20, max=60, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='Total jam kerja dalam 7 hari', applies=['high']),
    dict(field='max_weekly_hours_low_medium', label='Jam kerja per minggu maksimal', unit='jam',
         default=48, min=20, max=60, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='Total jam kerja dalam 7 hari', applies=['medium', 'low']),

    # -- GROUP: Rotasi tugas aktif (opsional) ----------------------
    dict(field='max_tip_high', label='Jam tugas aktif maksimal', unit='jam',
         default=2.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Untuk tim yang bergiliran posisi di dalam shift (opsional, nonaktif bawaan)', applies=['high']),
    dict(field='max_tip_medium', label='Jam tugas aktif maksimal', unit='jam',
         default=3.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Untuk tim yang bergiliran posisi di dalam shift (opsional, nonaktif bawaan)', applies=['medium']),
    dict(field='max_tip_low', label='Jam tugas aktif maksimal', unit='jam',
         default=4.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Untuk tim yang bergiliran posisi di dalam shift (opsional, nonaktif bawaan)', applies=['low']),
    dict(field='min_break_tip_high', label='Istirahat minimal antar tugas aktif', unit='jam',
         default=0.50, min=0.25, max=2.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Jeda istirahat di dalam shift (opsional, nonaktif bawaan)', applies=['high']),
    dict(field='min_break_tip_medium', label='Istirahat minimal antar tugas aktif', unit='jam',
         default=0.75, min=0.25, max=2.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Jeda istirahat di dalam shift (opsional, nonaktif bawaan)', applies=['medium']),
    dict(field='min_break_tip_low', label='Istirahat minimal antar tugas aktif', unit='jam',
         default=1.00, min=0.25, max=2.0, step=0.25, kind='hard', group='Rotasi Tugas Aktif (opsional)',
         ref='Jeda istirahat di dalam shift (opsional, nonaktif bawaan)', applies=['low']),

    # -- GROUP: Shift malam ----------------------------------------
    dict(field='max_consecutive_night', label='Max shift malam berturut', unit='kali',
         default=2, min=1, max=3, step=1, kind='hard', group='Shift Malam',
         ref='Jumlah shift malam berturut-turut sebelum harus berganti atau libur'),
    dict(field='min_rest_after_1_night', label='Min rest setelah 1x malam', unit='jam',
         default=30, min=12, max=72, step=6, kind='hard', group='Shift Malam',
         ref='Istirahat setelah satu shift malam'),
    dict(field='min_rest_after_2_nights', label='Min rest setelah 2x malam', unit='jam',
         default=54, min=24, max=96, step=6, kind='hard', group='Shift Malam',
         ref='Istirahat setelah dua shift malam berturut-turut'),
    dict(field='night_window_start', label='Awal jam malam', unit='LT',
         default=1.5, min=0.0, max=6.0, step=0.5, kind='hard', group='Shift Malam',
         ref='Shift yang menyentuh rentang jam malam dihitung sebagai shift malam'),
    dict(field='night_window_end', label='Akhir jam malam', unit='LT',
         default=5.5, min=0.0, max=8.0, step=0.5, kind='hard', group='Shift Malam',
         ref='Shift yang menyentuh rentang jam malam dihitung sebagai shift malam'),

    # -- GROUP: Cuti, izin, diklat ---------------------------------
    dict(field='min_leave_block', label='Min durasi cuti berturut', unit='hari',
         default=2, min=1, max=14, step=1, kind='hard', group='Cuti, Izin & Diklat',
         ref='Cuti diambil minimal sekian hari berturut-turut'),
    dict(field='min_permit_block', label='Min durasi izin berturut', unit='hari',
         default=1, min=1, max=7, step=1, kind='hard', group='Cuti, Izin & Diklat',
         ref='Izin minimal sekian hari'),
    dict(field='max_leave_ratio_per_day', label='Max personel cuti/izin per hari', unit='%',
         default=20, min=5, max=50, step=5, kind='soft', group='Cuti, Izin & Diklat',
         ref='Menjaga ketersediaan personel harian saat cuti terakomodir'),

    # -- GROUP: Kebutuhan personel ---------------------------------
    # Nilai sebenarnya diatur per pola kerja oleh admin.
    dict(field='min_controllers_per_shift', label='Personel minimal per shift', unit='orang',
         default=3, min=2, max=12, step=1, kind='hard', group='Kebutuhan Personel',
         ref='Jumlah personel yang wajib ada di setiap shift'),
    dict(field='target_controllers_per_shift', label='Target personel per shift', unit='orang',
         default=6, min=2, max=20, step=1, kind='soft', group='Kebutuhan Personel',
         ref='Jumlah ideal; bersifat soft agar tidak memaksa jadwal saat personel terbatas'),
    dict(field='min_rest_slot_per_shift', label='Personel cadangan dalam rotasi tugas aktif', unit='orang',
         default=1, min=0, max=4, step=1, kind='hard', group='Kebutuhan Personel',
         ref='Dipakai aturan jam tugas aktif (opsional, nonaktif bawaan)'),

    # -- GROUP: Soft constraint (keadilan & preferensi) ------------
    dict(field='max_shift_share', label='Max porsi 1 jenis shift', unit='%',
         default=40, min=20, max=100, step=5, kind='soft', group='Keadilan Distribusi',
         ref='Distribusi shift merata antar personel'),
    dict(field='max_workload_spread', label='Max selisih jam kerja antar personel', unit='jam',
         default=12, min=0, max=80, step=2, kind='soft', group='Keadilan Distribusi',
         ref='Beban jam kerja dibagi merata antar personel'),
    dict(field='max_night_spread', label='Max selisih shift malam antar personel', unit='kali',
         default=2, min=0, max=10, step=1, kind='soft', group='Keadilan Distribusi',
         ref='Beban shift malam dibagi adil'),
    dict(field='min_weekend_off', label='Min libur akhir pekan per personel', unit='hari',
         default=2, min=0, max=10, step=1, kind='soft', group='Keadilan Distribusi',
         ref='Kesejahteraan personel dalam periode roster'),
    dict(field='max_isolated_off', label='Max libur terisolasi (1 hari)', unit='kali',
         default=2, min=0, max=15, step=1, kind='soft', group='Keadilan Distribusi',
         ref='Libur menumpuk lebih memulihkan daripada tersebar 1-1 hari'),
]


# ==================================================================
# BOBOT PENALTI - juga bisa diubah dari web
# ==================================================================

WEIGHT_SCHEMA: List[Dict[str, Any]] = [
    dict(field='consecutive',      label='Hari kerja berturut',      default=60.0, kind='hard'),
    dict(field='rest_after_block', label='Rest setelah blok',        default=50.0, kind='hard'),
    dict(field='rest_between',     label='Jeda antar shift',         default=80.0, kind='hard'),
    dict(field='weekly_hours',     label='Jam mingguan',             default=40.0, kind='hard'),
    dict(field='shift_duration',   label='Durasi shift',             default=45.0, kind='hard'),
    dict(field='night_consec',     label='Malam berturut',           default=70.0, kind='hard'),
    dict(field='night_rest',       label='Rest pasca malam',         default=65.0, kind='hard'),
    dict(field='night_morning',    label='Malam sehari dgn pagi',    default=55.0, kind='hard'),
    dict(field='min_staffing',     label='Min personel/shift',       default=90.0, kind='hard'),
    dict(field='leave_block',      label='Blok cuti/izin minimum',   default=35.0, kind='hard'),
    dict(field='tip_feasible',     label='Jam tugas aktif',      default=30.0, kind='hard'),
    dict(field='understaffed',     label='Di bawah target personel', default=3.0,  kind='soft'),
    dict(field='shift_imbalance',  label='Distribusi shift',         default=2.0,  kind='soft'),
    dict(field='workload_spread',  label='Selisih jam kerja',        default=2.5,  kind='soft'),
    dict(field='night_spread',     label='Selisih shift malam',      default=2.0,  kind='soft'),
    dict(field='weekend_off',      label='Libur akhir pekan',        default=1.5,  kind='soft'),
    dict(field='isolated_off',     label='Libur terisolasi',         default=1.0,  kind='soft'),
    dict(field='leave_cluster',    label='Cuti menumpuk sehari',     default=2.0,  kind='soft'),
]


# ==================================================================
# DEFINISI SHIFT CADANGAN
# Dipakai bila pola kerja tidak mengirim shift (mis. oleh bench.py).
# Di aplikasi, shift selalu berasal dari pola kerja (core/patterns.py).
# ==================================================================

SHIFT_SCHEMA: Dict[str, List[Dict[str, Any]]] = {
    # Profil 'high': operasional 24 jam, 5 shift
    'high': [
        dict(id='S1', name='Shift I',   start=6.0,  end=12.0, is_night=False),
        dict(id='S2', name='Shift II',  start=8.0,  end=14.0, is_night=False),
        dict(id='S3', name='Shift III', start=14.0, end=20.0, is_night=False),
        dict(id='S4', name='Shift IV',  start=16.0, end=22.0, is_night=False),
        dict(id='S5', name='Shift V',   start=22.0, end=6.0,  is_night=True),
    ],
    # Profil 'medium': 2 shift
    'medium': [
        dict(id='S1', name='Shift I',  start=6.0,  end=15.0, is_night=False),
        dict(id='S2', name='Shift II', start=15.0, end=24.0, is_night=False),
    ],
    # Profil 'low': 1 shift
    'low': [
        dict(id='S1', name='Shift I', start=6.0, end=18.0, is_night=False),
    ],
}


# ==================================================================
# HELPER
# ==================================================================

def default_constraint_values() -> Dict[str, Any]:
    """Nilai bawaan seluruh constraint."""
    return {c['field']: c['default'] for c in CONSTRAINT_SCHEMA}


def default_weight_values() -> Dict[str, float]:
    return {w['field']: float(w['default']) for w in WEIGHT_SCHEMA}


def sanitize_constraints(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ambil nilai dari web, clamp ke [min, max] schema, buang field tak dikenal.
    Field yang tidak dikirim memakai default.
    """
    out = default_constraint_values()
    if not payload:
        return out
    index = {c['field']: c for c in CONSTRAINT_SCHEMA}
    for k, v in payload.items():
        spec = index.get(k)
        if spec is None:
            continue
        try:
            val = float(v)
        except (TypeError, ValueError):
            continue
        val = max(float(spec['min']), min(float(spec['max']), val))
        out[k] = val if isinstance(spec['default'], float) else int(round(val))
    return out


def sanitize_weights(payload: Dict[str, Any]) -> Dict[str, float]:
    out = default_weight_values()
    if not payload:
        return out
    valid = set(out.keys())
    for k, v in payload.items():
        if k not in valid:
            continue
        try:
            out[k] = max(0.0, min(500.0, float(v)))
        except (TypeError, ValueError):
            continue
    return out


def sanitize_shifts(category: str, payload: Any) -> List[Dict[str, Any]]:
    """
    Terima definisi shift kustom dari web. Fallback ke SHIFT_SCHEMA.
    Setiap shift: {id, name, start, end, is_night}
    """
    base = SHIFT_SCHEMA.get(category, SHIFT_SCHEMA['low'])
    if not payload or not isinstance(payload, list):
        return [dict(s) for s in base]
    out = []
    for i, s in enumerate(payload):
        if not isinstance(s, dict):
            continue
        try:
            start = float(s.get('start', 6.0)) % 24.0
            end   = float(s.get('end', 12.0)) % 24.0 or 24.0
        except (TypeError, ValueError):
            continue
        sid = str(s.get('id') or 'S%d' % (i + 1))
        out.append(dict(
            id       = sid,
            name     = str(s.get('name') or 'Shift %d' % (i + 1)),
            start    = start,
            end      = end,
            is_night = bool(s.get('is_night', False)),
        ))
    return out or [dict(s) for s in base]
