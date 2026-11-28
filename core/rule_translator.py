"""
Penerjemah aturan teks bebas -> aturan terstruktur, memakai Claude API.

Dipanggil SEKALI saat admin menekan "Terjemahkan" di web, BUKAN saat
optimasi berjalan. Hasilnya ditampilkan dulu ke admin untuk dikonfirmasi,
lalu disimpan oleh RulesStore (core/custom_rules.py). Evaluasi jadwal
sepenuhnya dilakukan Python.

Konfigurasi (file .env):
  ANTHROPIC_API_KEY    kunci API Anthropic (wajib)
  RULES_MODEL          model Claude (default: claude-opus-5-5)
"""

import json
import os
from typing import Any, Dict, List

from .custom_rules import (
    TEMPLATES, SPECIAL_CODES, WEEKDAY_NAMES, RuleError, normalize_rule,
)

DEFAULT_MODEL = 'claude-opus-5-5'


class TranslatorError(RuntimeError):
    """Gagal menerjemahkan (API tidak tersedia, kunci salah, ditolak, dll)."""


# ==================================================================
# SKEMA KELUARAN (structured outputs)
# ==================================================================

_NULLABLE_INT = {'anyOf': [{'type': 'integer'}, {'type': 'null'}]}

_RULE_SCHEMA = {
    'type': 'object',
    'properties': {
        'template':    {'type': 'string', 'enum': list(TEMPLATES)},
        'kind':        {'type': 'string', 'enum': ['hard', 'soft']},
        'weight':      {'type': 'number'},
        'codes':       {'type': 'array', 'items': {'type': 'string'}},
        'sequence':    {'type': 'array', 'items': {'type': 'string'}},
        'max':         _NULLABLE_INT,
        'min':         _NULLABLE_INT,
        'period_days': _NULLABLE_INT,
        'personnel':   {'type': 'array', 'items': {'type': 'string'}},
        'sectors':     {'type': 'array', 'items': {'type': 'string'}},
        'days':        {'type': 'array', 'items': {'type': 'integer'}},
        'weekdays':    {'type': 'array', 'items': {'type': 'integer'}},
        'summary':     {'type': 'string'},
    },
    'required': ['template', 'kind', 'weight', 'codes', 'sequence', 'max',
                 'min', 'period_days', 'personnel', 'sectors', 'days',
                 'weekdays', 'summary'],
    'additionalProperties': False,
}

OUTPUT_SCHEMA = {
    'type': 'object',
    'properties': {
        'status':  {'type': 'string', 'enum': ['ok', 'unsupported', 'ambiguous']},
        'message': {'type': 'string'},
        'rules':   {'type': 'array', 'items': _RULE_SCHEMA},
    },
    'required': ['status', 'message', 'rules'],
    'additionalProperties': False,
}


# ==================================================================
# PROMPT
# ==================================================================

def _system_prompt() -> str:
    templates = '\n'.join('  - %s: %s' % (k, v) for k, v in TEMPLATES.items())
    weekdays = ', '.join('%d=%s' % (i, n) for i, n in enumerate(WEEKDAY_NAMES))
    return f"""Kamu adalah penerjemah aturan penjadwalan (rostering) shift kerja personel sebuah organisasi.
Admin menulis aturan dalam bahasa bebas (biasanya Bahasa Indonesia). Tugasmu memetakan aturan itu ke
satu atau beberapa aturan terstruktur yang akan dicek oleh program Python. Kamu tidak membuat jadwal.

Roster adalah tabel personel x hari. Tiap sel berisi satu kode: ID shift (mis. S1..S5) atau
OFF (libur biasa), LEAVE (cuti), PERMIT (izin), TRAINING (diklat), SICK (sakit).

Pola yang tersedia (field `template`):
{templates}

Arti field:
  - codes: kode yang diatur. Boleh ID shift atau kode khusus: {', '.join(SPECIAL_CODES)}.
    WORK = shift apa pun, NIGHT = shift malam, DAY = shift non-malam, NONWORK = libur/cuti/izin/diklat/sakit.
    Pakai NIGHT/WORK/DAY bila aturan tidak menyebut ID shift tertentu.
  - sequence: hanya untuk forbidden_sequence, urutan kode pada hari berturut-turut, mis. ["NIGHT","DAY"].
  - max / min: batas angka (jumlah hari, jumlah personel, selisih, atau jam untuk max_hours). null bila tidak dipakai.
  - period_days: panjang periode dalam hari (7 = per minggu). null = sepanjang periode roster (sebulan).
  - personnel: nama atau ID personel yang dikenai aturan. Kosong = semua personel.
  - sectors: sektor (mis. TWR, APP). Kosong = semua sektor.
  - days: tanggal dalam bulan (1-31) tempat aturan berlaku. Kosong = semua tanggal.
  - weekdays: hari dalam minggu ({weekdays}). Akhir pekan = [5,6]. Kosong = semua hari.
  - kind: "hard" bila aturan wajib/tidak boleh dilanggar (kata seperti wajib, harus, tidak boleh, dilarang,
    maksimal sesuai regulasi). "soft" bila preferensi (sebaiknya, diusahakan, kalau bisa, idealnya).
  - weight: bobot penalti. Hard biasanya 40-90, soft biasanya 1-5. Makin penting makin besar.
  - summary: kalimat singkat Bahasa Indonesia yang menjelaskan aturan terstruktur ini persis seperti yang akan dicek.

Aturan untuk kamu:
  - Satu kalimat boleh menghasilkan beberapa aturan terstruktur bila perlu.
  - status "ok" hanya bila seluruh maksud aturan dapat diwakili pola di atas tanpa mengubah artinya.
  - status "unsupported" bila aturan butuh informasi yang tidak ada di roster (mis. senioritas, rating lisensi,
    jam tugas aktif per posisi, preferensi pribadi yang tidak disebut) atau tidak cocok dengan pola mana pun.
    Kosongkan rules dan jelaskan alasannya di message.
  - status "ambiguous" bila angka, shift, atau personelnya tidak jelas. Kosongkan rules dan tulis di message
    pertanyaan yang perlu dijawab admin.
  - Jangan mengarang ID shift yang tidak ada di daftar shift yang diberikan.
  - message: untuk status ok, jelaskan singkat bagaimana sistem memahami aturan itu (Bahasa Indonesia).
"""


def _user_prompt(text: str, context: Dict[str, Any]) -> str:
    shifts = context.get('shifts') or []
    shift_lines = '\n'.join(
        '  - %s (%s): %s-%s%s' % (
            s.get('id'), s.get('name', ''), _hhmm(s.get('start')), _hhmm(s.get('end')),
            ', shift malam' if s.get('is_night') else '')
        for s in shifts) or '  (tidak ada data)'
    people = context.get('personnel') or []
    people_s = ', '.join('%s (%s)' % (p.get('name'), p.get('id')) for p in people[:200]) or '(tidak ada data)'
    return (
        'Kategori operasional: %s\n'
        'Shift yang ada:\n%s\n'
        'Personel saat ini: %s\n\n'
        'Aturan dari admin:\n"""\n%s\n"""'
        % (str(context.get('category') or '-').upper(), shift_lines, people_s, text.strip())
    )


def _hhmm(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return '?'
    h = int(v) % 24
    m = int(round((v - int(v)) * 60))
    return '%02d.%02d' % (h, m)


# ==================================================================
# API
# ==================================================================

def is_configured() -> bool:
    return bool(os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('ANTHROPIC_AUTH_TOKEN'))


def translate_rule(text: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    Terjemahkan satu teks aturan.

    Mengembalikan:
      { status: ok|unsupported|ambiguous, message: str, rules: [aturan
        terstruktur tervalidasi], model: str }

    Keluaran Claude selalu divalidasi ulang oleh normalize_rule(); aturan
    yang tidak lolos membuat status menjadi 'unsupported' sehingga tidak
    pernah tersimpan diam-diam dalam bentuk salah.
    """
    text = (text or '').strip()
    if not text:
        raise TranslatorError('Teks aturan masih kosong.')
    if len(text) > 2000:
        raise TranslatorError('Teks aturan terlalu panjang (maks 2000 karakter).')

    try:
        import anthropic
    except ImportError:
        raise TranslatorError('Library "anthropic" belum terpasang. Jalankan: pip install -r requirements.txt')

    if not is_configured():
        raise TranslatorError('ANTHROPIC_API_KEY belum diisi di file .env.')

    model = os.environ.get('RULES_MODEL') or DEFAULT_MODEL
    client = anthropic.Anthropic()

    try:
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=_system_prompt(),
            messages=[{'role': 'user', 'content': _user_prompt(text, context or {})}],
            output_config={
                'effort': 'medium',
                'format': {'type': 'json_schema', 'schema': OUTPUT_SCHEMA},
            },
            # Bila model utama menolak permintaan, server mencoba ulang
            # dengan model cadangan secara otomatis.
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
        )
    except anthropic.AuthenticationError:
        raise TranslatorError('ANTHROPIC_API_KEY tidak valid.')
    except anthropic.PermissionDeniedError:
        raise TranslatorError('API key tidak punya izin untuk model %s.' % model)
    except anthropic.NotFoundError:
        raise TranslatorError('Model %s tidak ditemukan. Periksa RULES_MODEL di .env.' % model)
    except anthropic.RateLimitError:
        raise TranslatorError('Batas pemakaian API tercapai. Coba lagi sebentar lagi.')
    except anthropic.BadRequestError as e:
        raise TranslatorError('Permintaan ke layanan pemroses aturan ditolak: %s' % e.message)
    except anthropic.APIStatusError as e:
        raise TranslatorError('Layanan pemroses aturan sedang bermasalah (HTTP %s). Coba lagi.' % e.status_code)
    except anthropic.APIConnectionError:
        raise TranslatorError('Tidak dapat terhubung ke layanan pemroses aturan. Periksa koneksi internet server.')

    if response.stop_reason == 'refusal':
        raise TranslatorError('Teks aturan ini tidak dapat diproses.')
    if response.stop_reason == 'max_tokens':
        raise TranslatorError('Hasil pemrosesan terpotong. Coba pecah aturan menjadi beberapa kalimat.')

    raw_text = next((b.text for b in response.content if b.type == 'text'), '')
    try:
        data = json.loads(raw_text)
    except ValueError:
        raise TranslatorError('Hasil pemrosesan aturan tidak dapat dibaca.')

    status = data.get('status', 'unsupported')
    message = str(data.get('message') or '')
    rules: List[Dict[str, Any]] = []

    if status == 'ok':
        errors = []
        for r in data.get('rules') or []:
            try:
                rules.append(normalize_rule(r))
            except RuleError as e:
                errors.append(str(e))
        if errors or not rules:
            status = 'unsupported'
            message = (message + ' ' if message else '') + \
                'Hasil terjemahan tidak lolos validasi: ' + '; '.join(errors or ['tidak ada aturan'])
            rules = []

    return {'status': status, 'message': message, 'rules': rules,
            'model': getattr(response, 'model', model)}
