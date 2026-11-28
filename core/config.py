"""
Definisi TUNGGAL seluruh parameter constraint rostering ATC.

Semua angka constraint hidup di sini sebagai metadata (bukan tersebar di
kodingan). Web UI membaca /api/constraints/schema untuk membangun form
secara otomatis, lalu mengirim balik nilai yang diubah user pada
/api/optimize. Menambah constraint baru = menambah satu entri di
CONSTRAINT_SCHEMA, tanpa menyentuh HTML.

Referensi:
  Dokumen Formulasi Kebutuhan Personel PLLP dengan Mempertimbangkan
  Manajemen Kelelahan 2025-2029, AirNav Indonesia.
  ICAO Annex 11 App.5, ICAO Doc 9966, KP DJU PR 15/2022.
"""

from typing import Dict, List, Any


# ==================================================================
# SCHEMA CONSTRAINT
# ------------------------------------------------------------------
# field    : nama atribut di ATCConstraints
# label    : teks yang muncul di web
# unit     : satuan (jam / hari / orang / %)
# default  : nilai sesuai dokumen Fatigue Management 2025-2029
# min,max  : batas input di web (pagar keamanan)
# step     : increment input number
# kind     : 'hard' | 'soft'
# ref      : rujukan dokumen (ditampilkan sebagai tooltip)
# group    : pengelompokan panel di web
# ==================================================================

CONSTRAINT_SCHEMA: List[Dict[str, Any]] = [

    # -- GROUP: Jam kerja shift ------------------------------------
    dict(field='max_shift_high', label='Max jam kerja shift (HIGH)', unit='jam',
         default=8, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='FM 2025-2029: maksimum jam kerja shift 8 jam'),
    dict(field='max_shift_medium', label='Max jam kerja shift (MEDIUM)', unit='jam',
         default=9, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='FM: traffic medium boleh diperpanjang hingga 12 jam'),
    dict(field='max_shift_low', label='Max jam kerja shift (LOW)', unit='jam',
         default=12, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='FM: traffic low boleh diperpanjang hingga 12 jam'),
    dict(field='max_shift_night', label='Max jam kerja shift malam', unit='jam',
         default=10, min=4, max=12, step=1, kind='hard', group='Jam Kerja Shift',
         ref='FM & ICAO Doc 9966: shift malam maksimum 10 jam'),

    # -- GROUP: Hari kerja berturut-turut --------------------------
    dict(field='max_consecutive_high', label='Max hari kerja berturut (HIGH)', unit='hari',
         default=5, min=3, max=7, step=1, kind='hard', group='Hari Kerja Berturut',
         ref='FM: maksimum 5 hari kerja berturut-turut'),
    dict(field='max_consecutive_low_medium', label='Max hari kerja berturut (MED/LOW)', unit='hari',
         default=6, min=3, max=7, step=1, kind='hard', group='Hari Kerja Berturut',
         ref='FM: lokasi low/medium boleh hingga 6 hari berturut-turut'),
    dict(field='min_rest_after_5_days', label='Min rest setelah blok < 6 hari', unit='jam',
         default=48, min=24, max=96, step=6, kind='hard', group='Hari Kerja Berturut',
         ref='FM: 5 hari kerja diikuti minimum 48 jam libur'),
    dict(field='min_rest_after_6_days', label='Min rest setelah blok >= 6 hari', unit='jam',
         default=60, min=24, max=120, step=6, kind='hard', group='Hari Kerja Berturut',
         ref='FM: 6 hari kerja diikuti sekurang-kurangnya 60 jam libur'),

    # -- GROUP: Jeda & jam mingguan --------------------------------
    dict(field='min_rest_between_shifts', label='Min jeda antar shift', unit='jam',
         default=11, min=8, max=24, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='FM: minimum durasi tidak bekerja antar shift 11 jam'),
    dict(field='max_weekly_hours_high', label='Max jam/minggu (HIGH)', unit='jam',
         default=40, min=20, max=60, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='FM: jam kerja maksimal 1 minggu 40 jam'),
    dict(field='max_weekly_hours_low_medium', label='Max jam/minggu (MED/LOW)', unit='jam',
         default=60, min=20, max=60, step=1, kind='hard', group='Jeda & Jam Mingguan',
         ref='FM: lokasi low/medium dapat ditambah hingga 60 jam'),

    # -- GROUP: Jam pemanduan (time-in-position) -------------------
    dict(field='max_tip_high', label='Max jam tugas aktif (HIGH)', unit='jam',
         default=2.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: maksimum jam tugas aktif 2 jam'),
    dict(field='max_tip_medium', label='Max jam tugas aktif (MEDIUM)', unit='jam',
         default=3.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: traffic medium hingga 3 jam'),
    dict(field='max_tip_low', label='Max jam tugas aktif (LOW)', unit='jam',
         default=4.0, min=1.0, max=4.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: traffic low hingga 4 jam'),
    dict(field='min_break_tip_high', label='Min istirahat antar tugas aktif (HIGH)', unit='jam',
         default=0.50, min=0.25, max=2.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: istirahat sekurang-kurangnya 30 menit'),
    dict(field='min_break_tip_medium', label='Min istirahat antar tugas aktif (MEDIUM)', unit='jam',
         default=0.75, min=0.25, max=2.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: istirahat sekurang-kurangnya 45 menit'),
    dict(field='min_break_tip_low', label='Min istirahat antar tugas aktif (LOW)', unit='jam',
         default=1.00, min=0.25, max=2.0, step=0.25, kind='hard', group='Jam Tugas Aktif',
         ref='FM: istirahat sekurang-kurangnya 1 jam'),

    # -- GROUP: Dinas malam ----------------------------------------
    dict(field='max_consecutive_night', label='Max shift malam berturut', unit='kali',
         default=2, min=1, max=3, step=1, kind='hard', group='Shift Malam',
         ref='FM & ICAO Doc 9966: maksimum 2 kali shift malam'),
    dict(field='min_rest_after_1_night', label='Min rest setelah 1x malam', unit='jam',
         default=30, min=12, max=72, step=6, kind='hard', group='Shift Malam',
         ref='FM: setelah 1 kali shift malam istirahat minimum 30 jam'),
    dict(field='min_rest_after_2_nights', label='Min rest setelah 2x malam', unit='jam',
         default=54, min=24, max=96, step=6, kind='hard', group='Shift Malam',
         ref='FM & ICAO Doc 9966: setelah 2 kali berturut istirahat minimum 54 jam'),
    dict(field='night_window_start', label='Awal window shift malam', unit='LT',
         default=1.5, min=0.0, max=6.0, step=0.5, kind='hard', group='Shift Malam',
         ref='ICAO Doc 9966: shift malam dimulai 01.30 waktu setempat'),
    dict(field='night_window_end', label='Akhir window shift malam', unit='LT',
         default=5.5, min=0.0, max=8.0, step=0.5, kind='hard', group='Shift Malam',
         ref='ICAO Doc 9966: berakhir 05.29 waktu setempat'),

    # -- GROUP: Cuti, izin, diklat ---------------------------------
    dict(field='min_leave_block', label='Min durasi cuti berturut', unit='hari',
         default=2, min=1, max=14, step=1, kind='hard', group='Cuti, Izin & Diklat',
         ref='Kebijakan organisasi: cuti diambil minimal 2 hari berturut-turut'),
    dict(field='min_permit_block', label='Min durasi izin berturut', unit='hari',
         default=1, min=1, max=7, step=1, kind='hard', group='Cuti, Izin & Diklat',
         ref='Kebijakan organisasi: izin minimal 1 hari'),
    dict(field='max_leave_ratio_per_day', label='Max personel cuti/izin per hari', unit='%',
         default=20, min=5, max=50, step=5, kind='soft', group='Cuti, Izin & Diklat',
         ref='Menjaga ketersediaan personel harian saat cuti terakomodir'),

    # -- GROUP: Kebutuhan personel ---------------------------------
    # PERHATIAN - angka pada grup ini BELUM terverifikasi untuk kategori HIGH.
    # Dokumen raker hanya memuat contoh log position untuk MEDIUM (hal. 24-25)
    # dan LOW (hal. 26), keduanya 3 personel TWR per shift. Tidak ada halaman
    # setara untuk HIGH. Angka resmi HIGH (termasuk pemisahan sektor TWR/APP
    # di JATSC) diperkirakan berada pada dokumen rujukan no. 07 "Formulasi
    # Kebutuhan Personel PLLP dengan Manajemen Kelelahan 2025-2029" yang
    # tidak disertakan. Harap konfirmasi sebelum dipakai untuk operasional.
    dict(field='min_controllers_per_shift', label='Min personel per shift', unit='orang',
         default=3, min=2, max=12, step=1, kind='hard', group='Kebutuhan Personel',
         ref='ASUMSI - ekstrapolasi log position MEDIUM/LOW (hal. 24-26): '
             '3 personel (ASST/TWR/REST). Belum ada rujukan resmi untuk HIGH.'),
    dict(field='target_controllers_per_shift', label='Target personel per shift', unit='orang',
         default=6, min=2, max=20, step=1, kind='soft', group='Kebutuhan Personel',
         ref='ASUMSI - warisan nilai kode sebelumnya, bukan dari dokumen. '
             'Bersifat soft agar tidak memaksa jadwal bila personel terbatas.'),
    dict(field='min_rest_slot_per_shift', label='Min slot REST dalam log position', unit='orang',
         default=1, min=0, max=4, step=1, kind='hard', group='Kebutuhan Personel',
         ref='Log position hal. 24-26: selalu ada 1 personel pada slot REST'),

    # -- GROUP: Soft constraint (keadilan & preferensi) ------------
    dict(field='max_shift_share', label='Max porsi 1 jenis shift', unit='%',
         default=40, min=20, max=100, step=5, kind='soft', group='Keadilan Distribusi',
         ref='Distribusi shift merata antar personel'),
    dict(field='max_workload_spread', label='Max selisih jam kerja antar personel', unit='jam',
         default=12, min=0, max=80, step=2, kind='soft', group='Keadilan Distribusi',
         ref='Optimalisasi jam tugas aktif personel (tujuan rostering #1)'),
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
# DEFINISI SHIFT - juga editable dari web
# ==================================================================

SHIFT_SCHEMA: Dict[str, List[Dict[str, Any]]] = {
    # HIGH / OH 24 jam (contoh: JATSC Soekarno-Hatta)
    'high': [
        dict(id='S1', name='Shift I',   start=6.0,  end=12.0, is_night=False),
        dict(id='S2', name='Shift II',  start=8.0,  end=14.0, is_night=False),
        dict(id='S3', name='Shift III', start=14.0, end=20.0, is_night=False),
        dict(id='S4', name='Shift IV',  start=16.0, end=22.0, is_night=False),
        dict(id='S5', name='Shift V',   start=22.0, end=6.0,  is_night=True),
    ],
    # MEDIUM / OH < 24 jam
    'medium': [
        dict(id='S1', name='Shift I',  start=6.0,  end=15.0, is_night=False),
        dict(id='S2', name='Shift II', start=15.0, end=24.0, is_night=False),
    ],
    # LOW / OH <= 12 jam
    'low': [
        dict(id='S1', name='Shift I', start=6.0, end=18.0, is_night=False),
    ],
}


# ==================================================================
# PRESET LOKASI
# ==================================================================

LOCATION_PRESETS: Dict[str, Dict[str, Any]] = {
    # Implementasi tahap ini: rating/sektor TWR saja.
    # Mesin tetap mendukung banyak sektor (lihat 'jatsc_twr_app'); bila kelak
    # APP diaktifkan, cukup ganti preset tanpa mengubah kode.
    'jatsc': {
        'label':    'JATSC - Soekarno-Hatta (HIGH, TWR)',
        'category': 'high',
        'sectors':  ['TWR'],
        'overrides': {
            'min_controllers_per_shift':    3,
            'target_controllers_per_shift': 6,
            'max_consecutive_high':         5,
            'max_weekly_hours_high':        40,
            'max_tip_high':                 2.0,
            'min_break_tip_high':           0.50,
        },
        'note': 'OH 24 jam, 5 shift, rating TWR.',
    },
    'jatsc_twr_app': {
        'label':    'JATSC - TWR + APP (belum dipakai)',
        'category': 'high',
        'sectors':  ['TWR', 'APP'],
        'overrides': {
            'min_controllers_per_shift':    3,
            'target_controllers_per_shift': 6,
            'max_consecutive_high':         5,
            'max_weekly_hours_high':        40,
            'max_tip_high':                 2.0,
            'min_break_tip_high':           0.50,
        },
        'note': 'Cadangan bila sektor APP nanti ikut dijadwalkan terpisah. '
                'Kebutuhan personel per sektor perlu dikonfirmasi lebih dulu.',
    },
    'medium_generic': {
        'label':    'Kategori MEDIUM (OH < 24 jam)',
        'category': 'medium',
        'sectors':  ['TWR'],
        'overrides': {'min_controllers_per_shift': 3, 'target_controllers_per_shift': 3},
        'note': '2 shift x 9 jam, log position 3 personel per shift.',
    },
    'low_generic': {
        'label':    'Kategori LOW (OH <= 12 jam)',
        'category': 'low',
        'sectors':  ['TWR'],
        'overrides': {'min_controllers_per_shift': 3, 'target_controllers_per_shift': 3},
        'note': '1 shift x 12 jam, log position 3 personel.',
    },
}


# ==================================================================
# HELPER
# ==================================================================

def default_constraint_values() -> Dict[str, Any]:
    """Nilai default seluruh constraint sesuai dokumen."""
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
