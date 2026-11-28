"""
Penerjemah teks bebas memakai Claude API:
  - aturan tambahan  -> aturan terstruktur (translate_rule)
  - pola kerja baru  -> daftar shift + nilai aturan utama (translate_pattern)

Dipanggil SEKALI saat admin menekan "Terjemahkan" di web, BUKAN saat
optimasi berjalan. Hasilnya ditampilkan dulu ke admin untuk dikonfirmasi,
lalu disimpan oleh RulesStore (core/custom_rules.py). Evaluasi jadwal
sepenuhnya dilakukan Python.

Konfigurasi (file .env):
  ANTHROPIC_API_KEY    kunci API Anthropic (wajib)
  ANTHROPIC_MODEL      model Claude (default: claude-sonnet-5-5; RULES_MODEL lama juga dibaca)
"""

import json
import os
from typing import Any, Dict, List

from .patterns import PARAMS as PATTERN_PARAMS, MAX_SHIFTS, PatternError, normalize_pattern
from .custom_rules import (
    TEMPLATES, SPECIAL_CODES, WEEKDAY_NAMES, RuleError, normalize_rule,
)

DEFAULT_MODEL = 'claude-sonnet-5-5'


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
  - sectors: tim/unit personel bila disebut (mis. GUDANG, KASIR). Kosong = semua personel.
  - days: tanggal dalam bulan (1-31) tempat aturan berlaku. Kosong = semua tanggal.
  - weekdays: hari dalam minggu ({weekdays}). Akhir pekan = [5,6]. Kosong = semua hari.
  - kind: "hard" bila aturan wajib/tidak boleh dilanggar (kata seperti wajib, harus, tidak boleh, dilarang,
    maksimal sesuai regulasi). "soft" bila preferensi (sebaiknya, diusahakan, kalau bisa, idealnya).
  - weight: bobot penalti. Hard biasanya 40-90, soft biasanya 1-5. Makin penting makin besar.
  - summary: kalimat singkat Bahasa Indonesia yang menjelaskan aturan terstruktur ini persis seperti yang akan dicek.

Aturan untuk kamu:
  - Satu kalimat boleh menghasilkan beberapa aturan terstruktur bila perlu.
  - status "ok" hanya bila seluruh maksud aturan dapat diwakili pola di atas tanpa mengubah artinya.
  - status "unsupported" bila aturan butuh informasi yang tidak ada di roster (mis. senioritas, sertifikasi,
    posisi kerja di dalam shift, preferensi pribadi yang tidak disebut) atau tidak cocok dengan pola mana pun.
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
        'Pola kerja: %s\n'
        'Shift yang ada:\n%s\n'
        'Personel saat ini: %s\n\n'
        'Aturan dari admin:\n"""\n%s\n"""'
        % (str(context.get('pattern') or context.get('category') or '-'), shift_lines, people_s, text.strip())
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


def _call_claude(system: str, user: str, schema: Dict[str, Any]):
    """Panggil Claude dengan keluaran JSON terstruktur. Mengembalikan (data, model)."""
    try:
        import anthropic
    except ImportError:
        raise TranslatorError('Library "anthropic" belum terpasang. Jalankan: pip install -r requirements.txt')

    if not is_configured():
        raise TranslatorError('ANTHROPIC_API_KEY belum diisi di file .env.')

    model = (os.environ.get('ANTHROPIC_MODEL') or os.environ.get('RULES_MODEL') or DEFAULT_MODEL).strip()
    client = anthropic.Anthropic()

    try:
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            messages=[{'role': 'user', 'content': user}],
            output_config={
                'effort': 'medium',
                'format': {'type': 'json_schema', 'schema': schema},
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
        raise TranslatorError('Model %s tidak ditemukan. Periksa ANTHROPIC_MODEL di .env.' % model)
    except anthropic.RateLimitError:
        raise TranslatorError('Batas pemakaian API tercapai. Coba lagi sebentar lagi.')
    except anthropic.BadRequestError as e:
        raise TranslatorError('Permintaan ke layanan pemroses teks ditolak: %s' % e.message)
    except anthropic.APIStatusError as e:
        raise TranslatorError('Layanan pemroses aturan sedang bermasalah (HTTP %s). Coba lagi.' % e.status_code)
    except anthropic.APIConnectionError:
        raise TranslatorError('Tidak dapat terhubung ke layanan pemroses teks. Periksa koneksi internet server.')

    if response.stop_reason == 'refusal':
        raise TranslatorError('Teks ini tidak dapat diproses.')
    if response.stop_reason == 'max_tokens':
        raise TranslatorError('Hasil pemrosesan terpotong. Coba persingkat teksnya.')

    raw_text = next((b.text for b in response.content if b.type == 'text'), '')
    try:
        data = json.loads(raw_text)
    except ValueError:
        raise TranslatorError('Hasil pemrosesan tidak dapat dibaca.')

    return data, getattr(response, 'model', model)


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

    data, used_model = _call_claude(_system_prompt(), _user_prompt(text, context or {}), OUTPUT_SCHEMA)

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
            'model': used_model}


# ==================================================================
# POLA KERJA DARI TEKS BEBAS
# ==================================================================

_NULLABLE_NUM = {'anyOf': [{'type': 'number'}, {'type': 'null'}]}

PATTERN_SCHEMA = {
    'type': 'object',
    'properties': {
        'status':  {'type': 'string', 'enum': ['ok', 'ambiguous', 'unsupported']},
        'message': {'type': 'string'},
        'pattern': {
            'type': 'object',
            'properties': dict({
                'name':        {'type': 'string'},
                'description': {'type': 'string'},
                'shifts': {'type': 'array', 'items': {
                    'type': 'object',
                    'properties': {'name':  {'type': 'string'},
                                   'start': {'type': 'number'},
                                   'end':   {'type': 'number'}},
                    'required': ['name', 'start', 'end'],
                    'additionalProperties': False}},
            }, **{p['key']: _NULLABLE_NUM for p in PATTERN_PARAMS}),
            'required': ['name', 'description', 'shifts'] + [p['key'] for p in PATTERN_PARAMS],
            'additionalProperties': False,
        },
    },
    'required': ['status', 'message', 'pattern'],
    'additionalProperties': False,
}


def _pattern_system_prompt() -> str:
    params = '\n'.join('  - %s: %s (%s)' % (p['key'], p['label'], p['unit']) for p in PATTERN_PARAMS)
    return f"""Kamu membantu admin aplikasi penjadwalan shift kerja (rostering) untuk organisasi apa pun
(rumah sakit, pabrik, toko, call center, keamanan, dan lain-lain). Admin menjelaskan pola kerja timnya
dengan kalimat biasa dalam Bahasa Indonesia. Ubah penjelasan itu menjadi pola kerja terstruktur.

Isi pattern:
  - name: nama pola yang singkat dan jelas, maksimal 40 karakter (mis. "3 shift 24 jam", "Shift kasir toko").
  - description: satu kalimat ringkas tentang pola ini.
  - shifts: daftar shift dalam sehari, maksimal {MAX_SHIFTS}. start dan end dalam jam desimal 0-24
    (07.30 = 7.5). Shift yang melewati tengah malam ditulis apa adanya, mis. start 23, end 7.
    Beri nama yang mudah dipahami (Pagi, Siang, Malam, Harian, dll).
  - Parameter aturan berikut diisi angka hanya bila disebut atau jelas tersirat. Selain itu isi null,
    sistem akan memakai nilai bawaan yang wajar:
{params}

Aturan untuk kamu:
  - status "ok" bila minimal jam shift-nya jelas.
  - status "ambiguous" bila jam shift tidak bisa ditentukan. Tulis pertanyaan untuk admin di message.
  - status "unsupported" bila teks bukan penjelasan pola kerja. Jelaskan alasannya di message.
  - Jangan mengarang angka aturan yang tidak disebut.
  - message: untuk status ok, jelaskan singkat bagaimana sistem memahami pola itu.
"""


def translate_pattern(text: str) -> Dict[str, Any]:
    """
    Terjemahkan penjelasan pola kerja menjadi pola terstruktur.

    Mengembalikan { status, message, pattern (sudah dinormalisasi, belum
    disimpan) | None, model }. Admin melihat hasilnya dulu sebelum menyimpan.
    """
    text = (text or '').strip()
    if not text:
        raise TranslatorError('Tulis penjelasan pola kerjanya dulu.')
    if len(text) > 2000:
        raise TranslatorError('Teks terlalu panjang (maks 2000 karakter).')

    data, used_model = _call_claude(_pattern_system_prompt(),
                                    'Penjelasan pola kerja dari admin:\n"""\n%s\n"""' % text,
                                    PATTERN_SCHEMA)
    status = data.get('status', 'unsupported')
    message = str(data.get('message') or '')
    pattern = None
    if status == 'ok':
        raw = data.get('pattern') or {}
        try:
            pattern = normalize_pattern({
                'name': raw.get('name'), 'description': raw.get('description'),
                'base': 'high', 'shifts': raw.get('shifts') or [],
                'params': {p['key']: raw.get(p['key']) for p in PATTERN_PARAMS},
                'source_text': text,
            })
        except PatternError as e:
            status, message = 'unsupported', (message + ' ' if message else '') + str(e)
    return {'status': status, 'message': message, 'pattern': pattern, 'model': used_model}
