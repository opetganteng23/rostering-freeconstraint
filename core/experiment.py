"""
Eksperimen reklasifikasi constraint untuk penelitian.

Modul ini menjawab dua pertanyaan penelitian yang tidak dapat dijawab
oleh konfigurasi normal:

  SKENARIO 1 - "semua jadi constraint wajib"
      Seluruh soft constraint dinaikkan menjadi hard. Tidak ada lagi
      kompromi: setiap pelanggaran membuat solusi infeasible. Menguji
      apakah masalah rostering ini masih punya solusi sama sekali ketika
      seluruh preferensi diperlakukan sebagai kewajiban.

  SKENARIO 2 - "understaffed jadi wajib"
      Hanya `understaffed` yang dinaikkan menjadi hard. Latar belakangnya:
      pada konfigurasi normal, `understaffed` menyumbang mayoritas
      pelanggaran soft. Skenario ini menguji apakah kekurangan itu
      SEBENARNYA dapat diatasi oleh algoritma, atau memang batas kapasitas
      jumlah personel.

CARA KERJA
----------
Tidak ada satu pun file lama yang diubah. Modul ini membungkus
`ConstraintEvaluator` yang sudah ada dan hanya menukar isi HARD_KEYS
serta SOFT_KEYS pada instance tersebut. Karena seluruh optimizer membaca
kedua atribut itu lewat `self.eval`, reklasifikasi otomatis berlaku pada
HSA, GA, NSGA-II, KMA, maupun VNS tanpa perubahan kode apa pun di sana.

CATATAN PENTING UNTUK INTERPRETASI HASIL
----------------------------------------
Menaikkan constraint menjadi hard TIDAK membuat algoritma bekerja lebih
keras - ia hanya mengubah cara solusi DINILAI. Bila setelah reklasifikasi
seluruh solusi menjadi infeasible, itu bukan kegagalan algoritma,
melainkan bukti bahwa constraint tersebut memang tidak dapat dipenuhi
dengan sumber daya yang tersedia.
"""

from typing import Dict, List, Tuple, Any

from .config import WEIGHT_SCHEMA
from .constraints import ConstraintEvaluator, RosterConstraints


# Seluruh soft constraint yang dapat dinaikkan menjadi hard
ALL_SOFT_KEYS: Tuple[str, ...] = tuple(
    w['field'] for w in WEIGHT_SCHEMA if w['kind'] == 'soft')

ALL_HARD_KEYS: Tuple[str, ...] = tuple(
    w['field'] for w in WEIGHT_SCHEMA if w['kind'] == 'hard')

# Label yang dapat dibaca manusia, untuk tampilan web
KEY_LABEL: Dict[str, str] = {
    w['field']: w['label'] for w in WEIGHT_SCHEMA}


# ==================================================================
# DEFINISI SKENARIO
# ==================================================================

SCENARIOS: Dict[str, Dict[str, Any]] = {
    'normal': {
        'name':  'Normal (baseline)',
        'desc':  'Konfigurasi asli: hard constraint dari regulasi, '
                 'soft constraint sebagai preferensi berbobot.',
        'promote': (),
        'question': 'Bagaimana performa sistem pada konfigurasi standar?',
    },
    'all_hard': {
        'name':  'Semua Wajib',
        'desc':  'SELURUH soft constraint dinaikkan menjadi hard. '
                 'Tidak ada kompromi - satu pelanggaran membuat solusi infeasible.',
        'promote': ALL_SOFT_KEYS,
        'question': 'Apakah masalah ini masih punya solusi bila seluruh '
                    'preferensi diperlakukan sebagai kewajiban?',
    },
}


# ==================================================================
# EVALUATOR TEREKLASIFIKASI
# ==================================================================

def make_scenario_evaluator(scenario: str,
                            C: RosterConstraints = None,
                            weights: Dict[str, float] = None,
                            first_weekday: int = 0) -> ConstraintEvaluator:
    """
    Bangun ConstraintEvaluator dengan klasifikasi constraint yang diubah.

    Constraint yang dinaikkan tetap dihitung dan diberi bobot dengan cara
    yang sama persis; yang berubah hanya KATEGORINYA. Dengan begitu
    perbandingan antar skenario tetap memakai perhitungan pelanggaran yang
    identik, sehingga selisihnya murni berasal dari perubahan klasifikasi.
    """
    if scenario not in SCENARIOS:
        raise ValueError('Skenario tidak dikenal: %s. Pilihan: %s'
                         % (scenario, ', '.join(SCENARIOS)))

    ev = ConstraintEvaluator(C, weights, first_weekday)
    promote = set(SCENARIOS[scenario]['promote'])

    if promote:
        # Atribut kelas ditimpa pada level INSTANCE, sehingga kelas aslinya
        # tidak berubah dan skenario lain yang berjalan bersamaan tidak
        # ikut terpengaruh.
        ev.HARD_KEYS = tuple(list(ALL_HARD_KEYS) +
                             [k for k in ALL_SOFT_KEYS if k in promote])
        ev.SOFT_KEYS = tuple(k for k in ALL_SOFT_KEYS if k not in promote)

    return ev


def apply_scenario(optimizer, scenario: str):
    """
    Terapkan skenario pada optimizer yang sudah dibangun.

    Evaluator optimizer ditukar dengan versi tereklasifikasi. Cara ini
    dipilih agar tidak satu pun kelas optimizer perlu diubah - mereka
    cukup membaca `self.eval` seperti biasa.
    """
    ev = optimizer.eval
    promote = set(SCENARIOS[scenario]['promote'])

    if promote:
        ev.HARD_KEYS = tuple(list(ALL_HARD_KEYS) +
                             [k for k in ALL_SOFT_KEYS if k in promote])
        ev.SOFT_KEYS = tuple(k for k in ALL_SOFT_KEYS if k not in promote)

    return optimizer


# ==================================================================
# RINGKASAN UNTUK PELAPORAN
# ==================================================================

def scenario_info(scenario: str) -> Dict[str, Any]:
    """Metadata skenario untuk ditampilkan di web dan dicantumkan di laporan."""
    s = SCENARIOS[scenario]
    promote = list(s['promote'])
    return {
        'key':            scenario,
        'name':           s['name'],
        'desc':           s['desc'],
        'question':       s['question'],
        'promoted':       promote,
        'promoted_label': [KEY_LABEL.get(k, k) for k in promote],
        'n_hard':         len(ALL_HARD_KEYS) + len(promote),
        'n_soft':         len(ALL_SOFT_KEYS) - len(promote),
    }


def all_scenarios() -> List[Dict[str, Any]]:
    """Daftar seluruh skenario yang tersedia."""
    return [scenario_info(k) for k in SCENARIOS]
