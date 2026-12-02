"""
Uji 5: akurasi penerjemah aturan teks bebas (Claude API).

Setiap kalimat di dataset_freetext.json diterjemahkan lewat
core.rule_translator.translate_rule, persis seperti tombol "Terjemahkan"
di halaman Aturan, lalu dibandingkan dengan labelnya:
  - status   : ok / unsupported / ambiguous harus sama dengan label,
  - template : pola aturan harus sama (untuk label ok),
  - field    : kind, codes, sequence, max, min, period_days, days, weekdays,
               dan personel yang dicantumkan pada label harus cocok.
Satu kalimat dihitung "tepat" bila status dan seluruh field berlabel cocok.

Butuh ANTHROPIC_API_KEY di .env (model mengikuti ANTHROPIC_MODEL, default
sama dengan aplikasi). Jawaban API disimpan ke hasil/uji5_jawaban.json,
sehingga penilaian bisa diulang tanpa memanggil API lagi (--rescore).

Pemakaian:
    python pengujian/uji_5_freetext.py              # panggil API lalu nilai
    python pengujian/uji_5_freetext.py --rescore    # nilai ulang dari jawaban tersimpan
    python pengujian/uji_5_freetext.py --limit 5    # coba 5 kalimat pertama
"""
import argparse
import csv
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
OUT = os.path.join(HERE, 'hasil')
os.makedirs(OUT, exist_ok=True)
ANS = os.path.join(OUT, 'uji5_jawaban.json')


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, '.env'))
    except ImportError:
        pass


def _norm_list(v):
    return [str(x).upper() for x in (v or [])]


def _match_field(key, want, rule):
    got = rule.get(key)
    if key == 'codes':
        return any(sorted(_norm_list(got)) == sorted(_norm_list(w)) for w in want)
    if key == 'sequence':
        return any(_norm_list(got) == _norm_list(w) for w in want)
    if key in ('days', 'weekdays'):
        return sorted(int(x) for x in (got or [])) == sorted(want)
    if key == 'personnel_any':
        names = [str(x).lower() for x in (rule.get('personnel') or [])]
        return any(str(w).lower() in names for w in want)
    if key in ('max', 'min', 'period_days'):
        try:
            return got is not None and float(got) == float(want)
        except (TypeError, ValueError):
            return False
    return str(got) == str(want)


def score_item(item, answer):
    """Kembalikan dict hasil penilaian satu kalimat."""
    res = {'no': item['no'], 'teks': item['teks'], 'label_status': item['status'],
           'status': answer.get('status', 'error'), 'pesan': answer.get('message', '')[:300]}
    rules = answer.get('rules') or []
    res['jumlah_aturan'] = len(rules)
    res['status_tepat'] = int(res['status'] == item['status'])
    exp = item.get('expect') or {}
    res['template_label'] = exp.get('template', '')
    if item['status'] != 'ok' or not res['status_tepat']:
        res['template'] = rules[0]['template'] if rules else ''
        # untuk label unsupported/ambiguous template dan field tidak dinilai
        res['template_tepat'] = '' if item['status'] != 'ok' else 0
        res['field_tepat'] = res['template_tepat']
        res['field_salah'] = '' if res['status_tepat'] else 'status'
        res['tepat'] = res['status_tepat']
        return res
    # pilih aturan dengan template yang sama dengan label (bila ada)
    cand = [r for r in rules if r.get('template') == exp.get('template')] or rules
    best, best_wrong = None, None
    for r in cand:
        wrong = [k for k, v in exp.items() if k != 'template' and not _match_field(k, v, r)]
        if best is None or len(wrong) < len(best_wrong):
            best, best_wrong = r, wrong
    res['template'] = best.get('template', '')
    res['template_tepat'] = int(best.get('template') == exp.get('template'))
    if not res['template_tepat']:
        best_wrong = ['template'] + best_wrong
    res['field_tepat'] = int(not best_wrong)
    res['field_salah'] = ', '.join(best_wrong)
    res['tepat'] = int(res['status_tepat'] and not best_wrong)
    res['aturan'] = json.dumps(rules, ensure_ascii=False)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', default=os.path.join(HERE, 'dataset_freetext.json'))
    ap.add_argument('--rescore', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()

    with open(a.dataset, encoding='utf-8') as f:
        ds = json.load(f)
    items = ds['items'][:a.limit] if a.limit else ds['items']

    answers = {}
    if os.path.exists(ANS):
        with open(ANS, encoding='utf-8') as f:
            answers = {int(k): v for k, v in json.load(f).get('answers', {}).items()}

    model = ''
    if not a.rescore:
        _load_env()
        from core import rule_translator as RT
        if not RT.is_configured():
            print('ANTHROPIC_API_KEY belum diisi di .env. Isi dulu, atau pakai --rescore.')
            sys.exit(1)
        for it in items:
            t0 = time.time()
            try:
                ans = RT.translate_rule(it['teks'], ds['konteks'])
            except Exception as e:
                ans = {'status': 'error', 'message': str(e), 'rules': []}
            ans['detik'] = round(time.time() - t0, 2)
            model = ans.get('model', model)
            answers[it['no']] = ans
            print('%2d  %-11s %-18s %.1fs  %s' % (it['no'], ans['status'],
                  (ans.get('rules') or [{}])[0].get('template', ''), ans['detik'], it['teks'][:60]))
            with open(ANS, 'w', encoding='utf-8') as f:
                json.dump({'model': model, 'answers': answers}, f, ensure_ascii=False, indent=1)
    else:
        with open(ANS, encoding='utf-8') as f:
            model = json.load(f).get('model', '')

    rows = [score_item(it, answers[it['no']]) for it in items if it['no'] in answers]
    for r in rows:
        r['detik'] = answers[r['no']].get('detik', '')
    keys = ['no', 'teks', 'label_status', 'status', 'status_tepat', 'template_label', 'template',
            'template_tepat', 'field_tepat', 'field_salah', 'tepat', 'jumlah_aturan', 'detik', 'pesan', 'aturan']
    with open(os.path.join(OUT, 'uji5_per_kalimat.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    ok_rows = [r for r in rows if r['label_status'] == 'ok']
    labels = ['ok', 'unsupported', 'ambiguous']
    conf = {l: {p: 0 for p in labels + ['error']} for l in labels}
    for r in rows:
        conf[r['label_status']][r['status'] if r['status'] in conf[r['label_status']] else 'error'] += 1
    summary = {
        'model': model, 'jumlah_kalimat': n,
        'akurasi_tepat_pct': round(100 * sum(r['tepat'] for r in rows) / n, 1) if n else 0,
        'akurasi_status_pct': round(100 * sum(r['status_tepat'] for r in rows) / n, 1) if n else 0,
        'akurasi_template_pct': round(100 * sum(r['template_tepat'] for r in ok_rows) / len(ok_rows), 1) if ok_rows else 0,
        'akurasi_field_pct': round(100 * sum(r['field_tepat'] for r in ok_rows) / len(ok_rows), 1) if ok_rows else 0,
        'waktu_rata_detik': round(sum(float(r['detik'] or 0) for r in rows) / n, 2) if n else 0,
        'matriks_status': conf,
    }
    for l in labels:
        sub = [r for r in rows if r['label_status'] == l]
        summary['tepat_%s' % l] = '%d/%d' % (sum(r['tepat'] for r in sub), len(sub))
    with open(os.path.join(OUT, 'uji5_ringkasan.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
