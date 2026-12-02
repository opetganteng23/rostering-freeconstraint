"""
Gabungkan seluruh hasil pengujian menjadi:
  - hasil/hasil_pengujian.xlsx   (semua tabel, satu sheet per bagian)
  - hasil/laporan_pengujian.pdf  (skenario, tabel ringkas, grafik, kesimpulan)
  - hasil/kuesioner_SUS.xlsx     (lembar kuesioner + rekap skor otomatis)

Skrip ini hanya membaca file di hasil/, jadi bisa diulang kapan saja tanpa
menjalankan optimasi lagi. Uji yang belum dijalankan ditandai di laporan.

Pemakaian:
    python pengujian/buat_laporan.py
Butuh: openpyxl, reportlab, matplotlib.
"""
import csv
import json
import os
import statistics
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'hasil')
FIG = os.path.join(OUT, 'grafik')
os.makedirs(FIG, exist_ok=True)

ALGOS = ['KMA', 'HSA', 'GA', 'NSGA-II', 'VNS']
COLORS = {'KMA': '#1d4ed8', 'HSA': '#94a3b8', 'GA': '#f59e0b', 'NSGA-II': '#10b981', 'VNS': '#ef4444'}
PATTERNS = ['3 shift 24 jam', '2 shift', '1 shift harian']


def read_csv(name):
    p = os.path.join(OUT, name)
    if not os.path.exists(p):
        return []
    with open(p, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = int(v) if v.lstrip('-').isdigit() else float(v)
            except (ValueError, AttributeError):
                pass
    return rows


def read_json(name):
    p = os.path.join(OUT, name)
    if not os.path.exists(p):
        return None
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def mean(v):
    v = list(v)
    return statistics.mean(v) if v else 0


def sd(v):
    v = list(v)
    return statistics.pstdev(v) if len(v) > 1 else 0


# ==================================================================
# RINGKASAN TIAP UJI
# ==================================================================
HARD_LABEL = {
    'consecutive': 'Hari kerja berturut', 'rest_after_block': 'Istirahat setelah blok kerja',
    'rest_between': 'Jeda antar shift', 'weekly_hours': 'Jam kerja mingguan',
    'shift_duration': 'Durasi shift', 'night_consec': 'Malam berturut',
    'night_rest': 'Istirahat setelah malam', 'night_morning': 'Malam lalu pagi',
    'min_staffing': 'Minimal personel per shift', 'leave_block': 'Blok cuti/izin',
    'tip_feasible': 'Jam tugas aktif'}
SOFT_LABEL = {
    'understaffed': 'Di bawah target personel', 'shift_imbalance': 'Distribusi shift tidak rata',
    'workload_spread': 'Selisih jam kerja', 'night_spread': 'Selisih shift malam',
    'weekend_off': 'Libur akhir pekan', 'isolated_off': 'Libur terisolasi',
    'leave_cluster': 'Cuti menumpuk sehari'}


def summary_u12(rows):
    out = []
    for p in PATTERNS:
        R = [r for r in rows if r['pola'] == p]
        if not R:
            continue
        out.append({
            'Pola kerja': p, 'Run': len(R),
            'Roster valid': '%d/%d' % (sum(r['valid'] for r in R), len(R)),
            'Persen valid': round(100 * sum(r['valid'] for r in R) / len(R), 1),
            'Hard rata-rata': round(mean(r['hard'] for r in R), 2),
            'Validasi silang (pelanggaran)': int(sum(r['cek_cuti_izin'] + r['cek_min_personel'] + r['cek_jeda_shift'] for r in R)),
            'Fitness rata-rata': round(mean(r['fitness'] for r in R), 4),
            'Fitness std': round(sd(r['fitness'] for r in R), 4),
            'Soft rata-rata': round(mean(r['soft'] for r in R), 1),
            'Penalti soft rata-rata': round(mean(r['penalti_soft'] for r in R), 1),
            'Std jam kerja': round(mean(r['jam_std'] for r in R), 2),
            'Gini jam kerja': round(mean(r['jam_gini'] for r in R), 4),
            'Selisih jam (maks-min)': round(mean(r['jam_selisih'] for r in R), 1),
            'Std shift malam': round(mean(r['malam_std'] for r in R), 2),
            'Gini shift malam': round(mean(r['malam_gini'] for r in R), 4),
            'Waktu rata-rata (detik)': round(mean(r['waktu_detik'] for r in R), 1),
        })
    return out


def soft_types_u12(rows):
    out = []
    keys = [k[2:] for k in (rows[0] if rows else {}) if k.startswith('S_')]
    for k in keys:
        row = {'Aturan soft': SOFT_LABEL.get(k, k)}
        for p in PATTERNS:
            R = [r for r in rows if r['pola'] == p]
            if R:
                row[p + ' (rata-rata)'] = round(mean(r['S_' + k] for r in R), 1)
                row[p + ' (run tanpa pelanggaran)'] = '%d/%d' % (sum(1 for r in R if r['S_' + k] == 0), len(R))
        out.append(row)
    return out


def hard_types_u12(rows):
    out = []
    keys = [k[2:] for k in (rows[0] if rows else {}) if k.startswith('H_')]
    for k in keys:
        row = {'Aturan hard': HARD_LABEL.get(k, k)}
        for p in PATTERNS:
            R = [r for r in rows if r['pola'] == p]
            if R:
                row[p] = int(sum(r['H_' + k] for r in R))
        out.append(row)
    for name, key in [('Validasi silang: cuti/izin/diklat/sakit utuh', 'cek_cuti_izin'),
                      ('Validasi silang: minimal personel per shift', 'cek_min_personel'),
                      ('Validasi silang: jeda antar shift', 'cek_jeda_shift')]:
        row = {'Aturan hard': name}
        for p in PATTERNS:
            R = [r for r in rows if r['pola'] == p]
            if R:
                row[p] = int(sum(r[key] for r in R))
        out.append(row)
    return out


def summary_u4(rows):
    out = []
    combos = sorted({(r['personel'], r['hari']) for r in rows})
    for n, d in combos:
        R = [r for r in rows if r['personel'] == n and r['hari'] == d]
        ok = [r for r in R if not r.get('error')]
        if not ok:
            out.append({'Personel': n, 'Hari': d, 'Run': len(R), 'Catatan': R[0].get('error', '')})
            continue
        out.append({
            'Personel': n, 'Hari': d, 'Run': len(ok),
            'Roster valid': '%d/%d' % (sum(r['valid'] for r in ok), len(ok)),
            'Hard rata-rata': round(mean(r['hard'] for r in ok), 1),
            'Soft rata-rata': round(mean(r['soft'] for r in ok), 1),
            'Fitness rata-rata': round(mean(r['fitness'] for r in ok), 4),
            'Waktu rata-rata (detik)': round(mean(r['waktu_detik'] for r in ok), 1),
            'Waktu (menit)': round(mean(r['waktu_detik'] for r in ok) / 60, 2),
            'Catatan': '' if all(r['valid'] for r in ok) else 'Personel tidak cukup untuk memenuhi semua aturan wajib',
        })
    return out


# ==================================================================
# GRAFIK
# ==================================================================
def charts(u3, conv, u4s, u12):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.size': 9, 'axes.spines.top': False, 'axes.spines.right': False})
    files = {}

    if u3:
        labels = [a for a in ALGOS if any(r['algoritma'] == a for r in u3)]
        data = [[r['fitness'] for r in u3 if r['algoritma'] == a] for a in labels]
        fig, ax = plt.subplots(figsize=(6.4, 3.0))
        bp = ax.boxplot(data, patch_artist=True, widths=0.55)
        ax.set_xticks(range(1, len(labels) + 1), labels)
        for patch, a in zip(bp['boxes'], labels):
            patch.set_facecolor(COLORS[a]); patch.set_alpha(0.55)
        ax.set_ylabel('Fitness (lebih tinggi lebih baik)')
        ax.set_title('Sebaran fitness per algoritma (%d run)' % len(data[0]))
        fig.tight_layout(); p = os.path.join(FIG, 'uji3_boxplot.png'); fig.savefig(p, dpi=200); plt.close(fig)
        files['box'] = p

        fig, ax = plt.subplots(figsize=(6.4, 2.6))
        t = [mean(r['waktu_detik'] for r in u3 if r['algoritma'] == a) for a in labels]
        ax.bar(labels, t, color=[COLORS[a] for a in labels])
        for i, v in enumerate(t):
            ax.text(i, v, '%.1f' % v, ha='center', va='bottom', fontsize=8)
        ax.set_ylabel('Detik per run'); ax.set_title('Waktu komputasi rata-rata')
        fig.tight_layout(); p = os.path.join(FIG, 'uji3_waktu.png'); fig.savefig(p, dpi=200); plt.close(fig)
        files['time'] = p

    if conv:
        fig, ax = plt.subplots(figsize=(6.4, 2.8))
        for a in ALGOS:
            if a in conv[0]:
                ax.plot([r['iterasi'] for r in conv], [r[a] for r in conv], label=a, color=COLORS[a], lw=1.6)
        ax.set_xlabel('Iterasi'); ax.set_ylabel('Fitness terbaik')
        ax.set_title('Kurva konvergensi rata-rata'); ax.legend(frameon=False, ncol=5, fontsize=8)
        fig.tight_layout(); p = os.path.join(FIG, 'uji3_konvergensi.png'); fig.savefig(p, dpi=200); plt.close(fig)
        files['conv'] = p

    if u4s:
        fig, ax = plt.subplots(figsize=(6.4, 2.8))
        days = sorted({r['Hari'] for r in u4s})
        for d, c in zip(days, ['#1d4ed8', '#f59e0b', '#ef4444', '#10b981']):
            R = [r for r in u4s if r['Hari'] == d and 'Waktu rata-rata (detik)' in r]
            ax.plot([r['Personel'] for r in R], [r['Waktu rata-rata (detik)'] for r in R],
                    marker='o', color=c, label='%d hari' % d)
        ax.set_xlabel('Jumlah personel'); ax.set_ylabel('Detik per run')
        ax.set_title('Skalabilitas KMA: waktu komputasi'); ax.legend(frameon=False)
        fig.tight_layout(); p = os.path.join(FIG, 'uji4_waktu.png'); fig.savefig(p, dpi=200); plt.close(fig)
        files['scale'] = p

    if u12:
        fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.5))
        labels = [p for p in PATTERNS if any(r['pola'] == p for r in u12)]
        for ax, key, title in [(axes[0], 'jam_gini', 'Gini jam kerja'), (axes[1], 'malam_std', 'Std shift malam')]:
            ax.bar(range(len(labels)), [mean(r[key] for r in u12 if r['pola'] == p) for p in labels], color='#1d4ed8')
            ax.set_xticks(range(len(labels)), [l.replace(' 24 jam', '') for l in labels], fontsize=8)
            ax.set_title(title, fontsize=9)
        fig.suptitle('Pemerataan beban (0 = merata sempurna)', fontsize=9)
        fig.tight_layout(); p = os.path.join(FIG, 'uji2_pemerataan.png'); fig.savefig(p, dpi=200); plt.close(fig)
        files['fair'] = p
    return files


# ==================================================================
# EXCEL
# ==================================================================
def write_excel(sheets, path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    head = PatternFill('solid', fgColor='1D4ED8')
    for name, rows, note in sheets:
        ws = wb.create_sheet(name[:31])
        r0 = 1
        if note:
            ws.cell(1, 1, note).font = Font(italic=True, color='475569')
            r0 = 3
        if not rows:
            ws.cell(r0, 1, 'Belum ada data. Jalankan skrip uji yang bersangkutan.')
            continue
        keys = []
        for r in rows:
            for k in r:
                if k not in keys and k not in ('kurva', 'aturan'):
                    keys.append(k)
        for j, k in enumerate(keys, 1):
            c = ws.cell(r0, j, k)
            c.font = Font(bold=True, color='FFFFFF'); c.fill = head
            c.alignment = Alignment(wrap_text=True, vertical='center')
        for i, r in enumerate(rows, r0 + 1):
            for j, k in enumerate(keys, 1):
                v = r.get(k, '')
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False)
                ws.cell(i, j, v)
                if k == 'Status':
                    color = {'Lulus': 'DCFCE7', 'Gagal': 'FEE2E2'}.get(v)
                    if color:
                        ws.cell(i, j).fill = PatternFill('solid', fgColor=color)
        for j, k in enumerate(keys, 1):
            width = max([len(str(k))] + [len(str(r.get(k, ''))) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(j)].width = min(60, max(9, width + 2))
        ws.freeze_panes = ws.cell(r0 + 1, 2)
    wb.save(path)


SUS_ITEMS = [
    'Saya berpikir akan sering menggunakan aplikasi ini.',
    'Saya merasa aplikasi ini terlalu rumit padahal bisa dibuat lebih sederhana.',
    'Saya merasa aplikasi ini mudah digunakan.',
    'Saya merasa butuh bantuan orang teknis untuk bisa menggunakan aplikasi ini.',
    'Saya merasa fitur-fitur di aplikasi ini terpadu dengan baik.',
    'Saya merasa ada banyak hal yang tidak konsisten di aplikasi ini.',
    'Saya rasa kebanyakan orang akan cepat belajar menggunakan aplikasi ini.',
    'Saya merasa aplikasi ini merepotkan untuk digunakan.',
    'Saya merasa percaya diri saat menggunakan aplikasi ini.',
    'Saya perlu belajar banyak hal sebelum bisa menggunakan aplikasi ini.',
]


def write_sus(path, respondents=20):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = 'Kuesioner'
    thin = Side(style='thin', color='CBD5E1')
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws['A1'] = 'Kuesioner System Usability Scale (SUS): Aplikasi Penjadwalan Shift AILO'
    ws['A1'].font = Font(bold=True, size=13)
    ws['A2'] = 'Nama/inisial: ____________   Peran: Admin / Pengguna   Tanggal: ____________'
    ws['A3'] = 'Beri tanda X pada angka yang paling sesuai. 1 = Sangat tidak setuju, 5 = Sangat setuju.'
    hdr = ['No', 'Pernyataan', '1', '2', '3', '4', '5']
    for j, h in enumerate(hdr, 1):
        c = ws.cell(5, j, h); c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1D4ED8'); c.alignment = Alignment(horizontal='center'); c.border = box
    for i, t in enumerate(SUS_ITEMS, 1):
        ws.cell(5 + i, 1, i).alignment = Alignment(horizontal='center', vertical='center')
        ws.cell(5 + i, 2, t).alignment = Alignment(wrap_text=True, vertical='center')
        for j in range(1, 8):
            ws.cell(5 + i, j).border = box
        ws.row_dimensions[5 + i].height = 30
    ws.column_dimensions['A'].width = 5
    ws.column_dimensions['B'].width = 70
    for col in 'CDEFG':
        ws.column_dimensions[col].width = 6
    ws.cell(17, 1, 'Saran atau masukan:').font = Font(bold=True)

    r = wb.create_sheet('Rekap skor')
    r['A1'] = 'Isi jawaban responden (1 sampai 5) di kolom P1 sampai P10. Skor SUS dan kategori dihitung otomatis.'
    r['A1'].font = Font(italic=True, color='475569')
    heads = ['Responden', 'Peran'] + ['P%d' % i for i in range(1, 11)] + ['Skor SUS', 'Kategori']
    for j, h in enumerate(heads, 1):
        c = r.cell(3, j, h); c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1D4ED8'); c.alignment = Alignment(horizontal='center')
    dv = DataValidation(type='whole', operator='between', formula1='1', formula2='5', allow_blank=True)
    r.add_data_validation(dv)
    for i in range(respondents):
        row = 4 + i
        r.cell(row, 1, 'R%d' % (i + 1))
        dv.add('C%d:L%d' % (row, row))
        odd = '+'.join('(%s%d-1)' % (get_column_letter(3 + k), row) for k in range(0, 10, 2))
        even = '+'.join('(5-%s%d)' % (get_column_letter(3 + k), row) for k in range(1, 10, 2))
        r.cell(row, 13, '=IF(COUNT(C{0}:L{0})=10,({1}+{2})*2.5,"")'.format(row, odd, even))
        r.cell(row, 14, '=IF(M{0}="","",IF(M{0}>=80.3,"A (Sangat baik)",IF(M{0}>=74,"B (Baik)",'
                        'IF(M{0}>=68,"C (Cukup)",IF(M{0}>=51,"D (Kurang)","F (Buruk)")))))'.format(row))
    last = 3 + respondents
    r.cell(last + 2, 12, 'Rata-rata').font = Font(bold=True)
    r.cell(last + 2, 13, '=IFERROR(AVERAGE(M4:M%d),"")' % last).font = Font(bold=True)
    r.cell(last + 3, 12, 'Jumlah responden').font = Font(bold=True)
    r.cell(last + 3, 13, '=COUNT(M4:M%d)' % last)
    r.cell(last + 5, 1, 'Cara hitung: pernyataan ganjil (1,3,5,7,9) skor = jawaban - 1; pernyataan genap (2,4,6,8,10) skor = 5 - jawaban; '
                        'jumlah semua skor x 2,5 menghasilkan nilai 0 sampai 100. Rata-rata di atas 68 tergolong layak (Bangor dkk., 2009).')
    r.column_dimensions['A'].width = 11
    r.column_dimensions['B'].width = 11
    r.column_dimensions['N'].width = 16
    wb.save(path)


# ==================================================================
# PDF
# ==================================================================
def write_pdf(path, ctx):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    ss = getSampleStyleSheet()
    H1 = ParagraphStyle('h1', parent=ss['Heading1'], fontSize=15, textColor=colors.HexColor('#0f172a'), spaceAfter=6)
    H2 = ParagraphStyle('h2', parent=ss['Heading2'], fontSize=12, textColor=colors.HexColor('#1d4ed8'), spaceBefore=10, spaceAfter=4)
    P = ParagraphStyle('p', parent=ss['BodyText'], fontSize=9, leading=12.5, alignment=TA_LEFT)
    S = ParagraphStyle('s', parent=P, fontSize=7.5, leading=9.5, textColor=colors.HexColor('#475569'))
    TC = ParagraphStyle('tc', parent=P, fontSize=7.2, leading=8.8)
    W = A4[0] - 3.2 * cm

    def table(rows, keys=None, widths=None, fs=7.2):
        if not rows:
            return Paragraph('<i>Belum ada data.</i>', P)
        keys = keys or list(rows[0].keys())
        data = [[Paragraph('<b>%s</b>' % k, TC) for k in keys]]
        for r in rows:
            data.append([Paragraph(str(r.get(k, '')), TC) for k in keys])
        t = Table(data, colWidths=widths or [W / len(keys)] * len(keys), repeatRows=1)
        st = [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dbeafe')),
              ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#cbd5e1')),
              ('VALIGN', (0, 0), (-1, -1), 'TOP'),
              ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2)]
        for i, r in enumerate(rows, 1):
            if r.get('Status') == 'Gagal':
                st.append(('BACKGROUND', (0, i), (-1, i), colors.HexColor('#fee2e2')))
        t.setStyle(TableStyle(st))
        return t

    def img(p, h=6.2):
        if p and os.path.exists(p):
            from reportlab.lib.utils import ImageReader
            iw, ih = ImageReader(p).getSize()
            return Image(p, width=W, height=W * ih / iw)
        return Spacer(1, 1)

    def footer(c, d):
        c.saveState()
        c.setFont('Helvetica', 7)
        c.setFillColor(colors.HexColor('#64748b'))
        c.drawString(1.6 * cm, 1.0 * cm, 'Laporan pengujian AILO Rostering, dibuat %s' % ctx['tanggal'])
        c.drawRightString(A4[0] - 1.6 * cm, 1.0 * cm, 'Halaman %d' % d.page)
        c.restoreState()

    story = []
    story += [Paragraph('Laporan Pengujian Aplikasi Penjadwalan Shift AILO', H1),
              Paragraph('Dibuat otomatis oleh <font face="Courier">pengujian/buat_laporan.py</font> pada %s. '
                        'Semua angka berasal dari file di folder <font face="Courier">pengujian/hasil/</font> '
                        'dan bisa dihasilkan ulang dengan skrip yang sama.' % ctx['tanggal'], P),
              Spacer(1, 6)]

    story.append(Paragraph('Ringkasan hasil', H2))
    story.append(table(ctx['ringkasan'], ['Uji', 'Tujuan', 'Hasil utama'], [3.2 * cm, 5.5 * cm, W - 8.7 * cm]))

    story.append(Paragraph('Lingkungan dan dataset', H2))
    story.append(Paragraph(ctx['lingkungan'], P))

    # ---- Uji 1 dan 2
    story.append(PageBreak())
    story.append(Paragraph('Uji 1. Kepatuhan hard constraint', H2))
    story.append(Paragraph(ctx['sken1'], P))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u12s'], ['Pola kerja', 'Run', 'Roster valid', 'Persen valid', 'Hard rata-rata',
                                     'Validasi silang (pelanggaran)', 'Waktu rata-rata (detik)']))
    story.append(Spacer(1, 4))
    story.append(Paragraph('Jumlah pelanggaran per aturan hard (total seluruh run):', S))
    story.append(table(ctx['u12h']))
    story.append(Paragraph('Uji 2. Kualitas soft constraint dan pemerataan', H2))
    story.append(Paragraph(ctx['sken2'], P))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u12s'], ['Pola kerja', 'Fitness rata-rata', 'Fitness std', 'Soft rata-rata',
                                     'Penalti soft rata-rata', 'Std jam kerja', 'Gini jam kerja',
                                     'Selisih jam (maks-min)', 'Std shift malam', 'Gini shift malam']))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u12soft']))
    story.append(KeepTogether([img(ctx['fig'].get('fair'))]))

    # ---- Uji 3
    story.append(PageBreak())
    story.append(Paragraph('Uji 3. Perbandingan KMA dengan algoritma pembanding', H2))
    story.append(Paragraph(ctx['sken3'], P))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u3s'], ['Algoritma', 'Run', 'Fitness rata-rata', 'Fitness terbaik', 'Fitness terburuk',
                                    'Simpangan baku', 'Run valid (hard=0)', 'Soft rata-rata',
                                    'Gini jam kerja', 'Waktu rata-rata (detik)', 'Peringkat Friedman']))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u3f']))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u3w']))
    story.append(Paragraph(ctx['kes3'], P))
    story.append(img(ctx['fig'].get('box')))
    story.append(img(ctx['fig'].get('conv')))
    story.append(img(ctx['fig'].get('time')))
    if ctx['u3bs']:
        story.append(Paragraph('Uji 3b. Perbandingan dengan 400 iterasi (default aplikasi)', H2))
        story.append(Paragraph(ctx['sken3b'], P))
        story.append(Spacer(1, 4))
        story.append(table(ctx['u3bs'], ['Algoritma', 'Run', 'Fitness rata-rata', 'Fitness terbaik', 'Fitness terburuk',
                                         'Simpangan baku', 'Run valid (hard=0)', 'Soft rata-rata',
                                         'Gini jam kerja', 'Waktu rata-rata (detik)', 'Peringkat Friedman']))
        story.append(Spacer(1, 4))
        story.append(table(ctx['u3bf']))
        story.append(Spacer(1, 4))
        story.append(table(ctx['u3bw']))

    # ---- Uji 4
    story.append(PageBreak())
    story.append(Paragraph('Uji 4. Skalabilitas', H2))
    story.append(Paragraph(ctx['sken4'], P))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u4s'], ['Personel', 'Hari', 'Run', 'Roster valid', 'Hard rata-rata', 'Soft rata-rata',
                                    'Fitness rata-rata', 'Waktu rata-rata (detik)', 'Waktu (menit)', 'Catatan']))
    story.append(Paragraph(ctx['kes4'], P))
    story.append(img(ctx['fig'].get('scale')))

    # ---- Uji 5
    story.append(Paragraph('Uji 5. Akurasi penerjemah aturan teks bebas', H2))
    story.append(Paragraph(ctx['sken5'], P))
    story.append(Spacer(1, 4))
    if ctx['u5s']:
        story.append(table(ctx['u5s']))
        story.append(Spacer(1, 4))
        story.append(table(ctx['u5rows'], ['no', 'teks', 'label_status', 'status', 'template_label', 'template',
                                           'field_salah', 'tepat'],
                           [0.7 * cm, 6.6 * cm, 1.7 * cm, 1.7 * cm, 2.1 * cm, 2.1 * cm, 2.0 * cm, W - 16.9 * cm]))
    else:
        story.append(Paragraph('<b>Belum dijalankan.</b> Uji ini memanggil Claude API dan memakai '
                               'ANTHROPIC_API_KEY di file .env laptop. Jalankan '
                               '<font face="Courier">python pengujian/uji_5_freetext.py</font> lalu '
                               '<font face="Courier">python pengujian/buat_laporan.py</font> untuk mengisi bagian ini.', P))

    # ---- Uji 6
    story.append(PageBreak())
    story.append(Paragraph('Uji 6. Black-box test per fitur', H2))
    story.append(Paragraph(ctx['sken6'], P))
    story.append(Spacer(1, 4))
    story.append(table(ctx['u6'], ['ID', 'Fitur', 'Skenario', 'Hasil yang diharapkan', 'Hasil aktual', 'Status'],
                       [1.2 * cm, 2.2 * cm, 4.6 * cm, 4.0 * cm, W - 13.6 * cm, 1.6 * cm]))
    story.append(Paragraph('Uji 6b. Kuesioner System Usability Scale (SUS)', H2))
    story.append(Paragraph(ctx['sken_sus'], P))
    story.append(Spacer(1, 4))
    story.append(table([{'No': i, 'Pernyataan': t, 'Skala': '1  2  3  4  5'} for i, t in enumerate(SUS_ITEMS, 1)],
                       ['No', 'Pernyataan', 'Skala'], [1 * cm, W - 4 * cm, 3 * cm]))

    story.append(Paragraph('Cara mengulang pengujian', H2))
    story.append(Paragraph(ctx['ulang'], P))

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.6 * cm,
                            title='Laporan Pengujian AILO Rostering', author='AILO Rostering')
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


# ==================================================================
# MAIN
# ==================================================================
def main():
    u12 = read_csv('uji1_2_per_run.csv')
    u3 = read_csv('uji3_per_run.csv')
    u3s = read_csv('uji3_ringkasan.csv')
    u3w = read_csv('uji3_wilcoxon.csv')
    u3f = read_csv('uji3_friedman.csv')
    conv = read_csv('uji3_konvergensi.csv')
    u3bs = read_csv('uji3_ni400_ringkasan.csv')
    u3bw = read_csv('uji3_ni400_wilcoxon.csv')
    u3bf = read_csv('uji3_ni400_friedman.csv')
    u3b = read_csv('uji3_ni400_per_run.csv')
    m3b = (read_json('uji3_ni400_mentah.json') or {}).get('config', {})
    u4 = read_csv('uji4_per_run.csv')
    u5rows = read_csv('uji5_per_kalimat.csv')
    u5j = read_json('uji5_ringkasan.json')
    u6 = read_csv('uji6_blackbox.csv')
    m12 = (read_json('uji1_2_mentah.json') or {}).get('config', {})
    m3 = (read_json('uji3_mentah.json') or {}).get('config', {})
    m4 = (read_json('uji4_mentah.json') or {}).get('config', {})

    u12s, u12h, u12soft = summary_u12(u12), hard_types_u12(u12), soft_types_u12(u12)
    u4s = summary_u4(u4) if u4 else []
    fig = charts(u3, conv, u4s, u12)

    u5s = []
    if u5j:
        u5s = [{'Model': u5j.get('model', ''), 'Kalimat': u5j['jumlah_kalimat'],
                'Tepat seluruhnya': '%s%%' % u5j['akurasi_tepat_pct'],
                'Status tepat': '%s%%' % u5j['akurasi_status_pct'],
                'Template tepat (label ok)': '%s%%' % u5j['akurasi_template_pct'],
                'Field tepat (label ok)': '%s%%' % u5j['akurasi_field_pct'],
                'Per status (ok / unsupported / ambiguous)': '%s / %s / %s' % (
                    u5j.get('tepat_ok'), u5j.get('tepat_unsupported'), u5j.get('tepat_ambiguous')),
                'Waktu rata-rata (detik)': u5j['waktu_rata_detik']}]

    auto6 = [r for r in u6 if str(r.get('Cara uji', '')).startswith('Otomatis')]
    lulus6 = sum(1 for r in auto6 if r['Status'] == 'Lulus')
    man6 = len(u6) - len(auto6)

    # ----- kalimat ringkasan
    def u12_line():
        if not u12s:
            return 'Belum dijalankan.'
        tot = sum(int(s['Roster valid'].split('/')[0]) for s in u12s)
        n = sum(s['Run'] for s in u12s)
        cross = sum(s['Validasi silang (pelanggaran)'] for s in u12s)
        return ('%d dari %d roster valid (%.0f%%), pelanggaran hard rata-rata %s. Validasi silang independen menemukan %d pelanggaran.'
                % (tot, n, 100 * tot / n, round(mean(s['Hard rata-rata'] for s in u12s), 2), cross))

    def u2_line():
        if not u12s:
            return 'Belum dijalankan.'
        return '; '.join('%s: fitness %.3f, Gini jam %.3f, std malam %.2f' % (
            s['Pola kerja'], s['Fitness rata-rata'], s['Gini jam kerja'], s['Std shift malam']) for s in u12s) + '.'

    best = max(u3s, key=lambda s: s['Fitness rata-rata']) if u3s else None
    kma = next((s for s in u3s if s['Algoritma'] == 'KMA'), None)

    def u3_line():
        if not u3s:
            return 'Belum dijalankan.'
        rank = sorted(u3s, key=lambda s: s['Peringkat Friedman'])
        txt = 'Peringkat Friedman: %s. ' % ', '.join('%s (%.2f)' % (s['Algoritma'], s['Peringkat Friedman']) for s in rank)
        if u3f:
            txt += 'Friedman p = %s. ' % u3f[0]['p-value']
        txt += 'KMA rata-rata %.4f (std %.4f), %.1f detik per run.' % (kma['Fitness rata-rata'], kma['Simpangan baku'], kma['Waktu rata-rata (detik)'])
        if u3bs:
            rb = sorted(u3bs, key=lambda s: s['Peringkat Friedman'])
            txt += ' Dengan 400 iterasi: %s.' % ', '.join('%s %.4f' % (s['Algoritma'], s['Fitness rata-rata']) for s in rb)
        return txt

    def u4_line():
        if not u4s:
            return 'Belum dijalankan.'
        ok = [s for s in u4s if 'Waktu rata-rata (detik)' in s]
        mx = max(ok, key=lambda s: s['Waktu rata-rata (detik)'])
        inval = [s for s in ok if s.get('Catatan')]
        t = 'Kasus terbesar (%d personel, %d hari) butuh %.1f menit per run. ' % (mx['Personel'], mx['Hari'], mx['Waktu (menit)'])
        if inval:
            t += 'Roster tidak valid pada: %s.' % ', '.join('%d personel/%d hari' % (s['Personel'], s['Hari']) for s in inval)
        else:
            t += 'Semua kombinasi menghasilkan roster valid.'
        return t

    ringkasan = [
        {'Uji': '1. Hard constraint', 'Tujuan': 'Roster mematuhi semua aturan wajib (target 0 pelanggaran).', 'Hasil utama': u12_line()},
        {'Uji': '2. Soft constraint', 'Tujuan': 'Kualitas roster: fitness, penalti soft, pemerataan jam dan shift malam.', 'Hasil utama': u2_line()},
        {'Uji': '3. Perbandingan', 'Tujuan': 'KMA dibandingkan HSA, GA, NSGA-II, VNS dengan uji Friedman dan Wilcoxon.', 'Hasil utama': u3_line()},
        {'Uji': '4. Skalabilitas', 'Tujuan': 'Waktu dan kualitas pada 10 sampai 100 personel, 1 sampai 3 bulan.', 'Hasil utama': u4_line()},
        {'Uji': '5. Teks bebas', 'Tujuan': 'Ketepatan penerjemahan aturan kalimat oleh Claude.',
         'Hasil utama': ('%s%% kalimat tepat seluruhnya, status tepat %s%% (%d kalimat, model %s).' % (
             u5j['akurasi_tepat_pct'], u5j['akurasi_status_pct'], u5j['jumlah_kalimat'], u5j.get('model', '')))
         if u5j else 'Dataset 40 kalimat dan skrip siap; belum dijalankan karena butuh API key di laptop.'},
        {'Uji': '6. Black-box dan SUS', 'Tujuan': 'Setiap fitur berjalan sesuai harapan; kuesioner kegunaan.',
         'Hasil utama': '%d dari %d kasus otomatis lulus; %d kasus manual dan kuesioner SUS siap diisi.' % (lulus6, len(auto6), man6)
         if u6 else 'Belum dijalankan.'},
    ]

    ni = m3.get('ni', m12.get('ni', 100))
    pop = m3.get('pop', m12.get('pop', 20))
    lingkungan = (
        'Pengujian memanggil mesin optimasi lewat jalur yang sama dengan aplikasi web (fungsi _run_config, '
        '_build_personnel, dan _build_optimizer di app.py, fitness mode gated dengan kalibrasi per job). '
        'Dataset personel dibangkitkan dengan seed tetap: sekitar 1 dari 6 orang cuti 3 hari, 1 dari 8 izin 1 hari, '
        '1 dari 10 diklat 2 hari, 1 dari 12 sakit 1 hari. Anggaran optimasi: %s iterasi, populasi %s. '
        'Catatan: aplikasi web memakai 400 iterasi secara default, jadi hasil di aplikasi umumnya sama atau lebih baik '
        'dari angka di laporan ini. Waktu diukur pada mesin uji %s inti CPU dengan beberapa run berjalan paralel, '
        'sehingga waktu per run di PC biasa bisa berbeda.' % (ni, pop, os.cpu_count()))

    sken1 = ('<b>Skenario.</b> KMA dijalankan pada tiga pola kerja bawaan (3 shift 24 jam, 2 shift, 1 shift harian), '
             '%s personel, %s hari, %s run dengan seed berbeda per pola. Roster disebut valid bila jumlah pelanggaran hard = 0. '
             'Sebagai pembanding independen, tiga aturan wajib diperiksa ulang dengan kode terpisah dari evaluator aplikasi: '
             'tanggal cuti/izin/diklat/sakit tidak tertimpa, jumlah personel setiap shift memenuhi minimum, dan jeda antar shift '
             'memenuhi batas. <b>Kriteria lulus:</b> 100%% roster valid dan validasi silang 0 pelanggaran.'
             % (m12.get('personnel', 30), m12.get('days', 30), m12.get('runs', 10)))
    sken2 = ('<b>Skenario.</b> Dari run yang sama dicatat fitness (0 sampai 1, makin tinggi makin baik), jumlah dan penalti '
             'pelanggaran soft per jenis, serta pemerataan beban: simpangan baku dan indeks Gini total jam kerja dan jumlah '
             'shift malam per personel (dihitung pada personel tanpa ketidakhadiran agar adil). Indeks Gini 0 berarti merata '
             'sempurna. Aplikasi belum punya isian preferensi per orang; preferensi diwakili aturan soft bawaan dan aturan tambahan '
             'admin, sehingga "preferensi terpenuhi" dilaporkan sebagai jumlah run tanpa pelanggaran untuk tiap aturan soft.')
    sken3 = ('<b>Skenario.</b> KMA, HSA, GA, NSGA-II, dan VNS masing-masing dijalankan %s kali pada pola %s, %s personel, %s hari, '
             'anggaran %s iterasi dan populasi %s. Run ke-i memakai seed yang sama di semua algoritma sehingga data berpasangan. '
             'Uji Friedman menguji apakah ada perbedaan antar kelima algoritma; uji Wilcoxon signed-rank membandingkan KMA dengan '
             'tiap pembanding dengan koreksi Holm untuk perbandingan berganda (alfa 0,05).'
             % (m3.get('runs', 30), m3.get('pattern', 'tiga-shift'), m3.get('personnel', 30), m3.get('days', 30), ni, pop))
    kes3 = ''
    if u3s and best:
        kes3 = ('<b>Pembacaan.</b> Fitness rata-rata tertinggi diraih %s (%.4f), sedangkan KMA %.4f. ' % (
            best['Algoritma'], best['Fitness rata-rata'], kma['Fitness rata-rata']))
        sig = [w for w in u3w if 'signifikan' in str(w.get('Kesimpulan', '')).lower() and 'tidak' not in str(w.get('Kesimpulan', '')).lower()]
        kes3 += ('Hasil Wilcoxon dengan koreksi Holm: %s. ' % '; '.join('%s: %s (p Holm %s)' % (
            w['Perbandingan'], w['Kesimpulan'], w['p Holm']) for w in u3w))
        kes3 += ('Perbandingan ini memakai jumlah iterasi yang sama, bukan jumlah evaluasi yang sama; algoritma berbasis populasi '
                 'seperti KMA melakukan lebih banyak evaluasi per iterasi daripada VNS, sehingga waktu komputasi juga perlu dibaca '
                 'bersama nilai fitness.')
    sken3b = ''
    if u3bs:
        kb = next((x for x in u3bs if x['Algoritma'] == 'KMA'), u3bs[0])
        bb = max(u3bs, key=lambda x: x['Fitness rata-rata'])
        sken3b = ('<b>Uji tambahan.</b> Karena aplikasi memakai 400 iterasi secara default, perbandingan diulang dengan '
                  '%s iterasi, %s run per algoritma, seed %s dan seterusnya. Fitness rata-rata tertinggi: %s (%.4f); KMA %.4f. '
                  'Hasil Wilcoxon (Holm): %s.' % (
                      m3b.get('ni', 400), m3b.get('runs', 10), m3b.get('seed', 2000), bb['Algoritma'], bb['Fitness rata-rata'],
                      kb['Fitness rata-rata'], '; '.join('%s: %s' % (w['Perbandingan'], w['Kesimpulan']) for w in u3bw)))
    sken4 = ('<b>Skenario.</b> KMA pada pola 3 shift 24 jam dengan kombinasi %s personel dan %s hari, %s run per kombinasi. '
             'Halaman web membatasi satu roster 7 sampai 31 hari; periode 60 dan 90 hari memanggil mesin optimasi langsung untuk '
             'mengukur batasnya. <b>Kriteria:</b> waktu tumbuh wajar terhadap ukuran masalah dan roster tetap valid selama '
             'jumlah personel mencukupi.' % (m4.get('sizes', '10,25,50,100').replace(',', ', '),
                                              m4.get('periods', '30,60,90').replace(',', ', '), m4.get('runs', 3)))
    kes4 = ''
    if u4s:
        kes4 = ('<b>Pembacaan.</b> ' + u4_line() + ' Pola 3 shift dengan minimal 3 orang per shift butuh 9 orang bekerja setiap hari; '
                'dengan 10 personel setiap orang harus bekerja hampir setiap hari, sehingga aturan hari kerja berturut dan istirahat '
                'tidak mungkin terpenuhi. Ini batas data, bukan kegagalan algoritma, dan aplikasi web sudah menolak jumlah personel '
                'di bawah kebutuhan minimal.')
    sken5 = ('<b>Skenario.</b> %s kalimat aturan berbahasa Indonesia diberi label: 30 kalimat yang bisa diwakili (status ok, '
             'mencakup 10 template aturan, hard dan soft, per personel, per tanggal, dan per hari dalam minggu), 5 kalimat di luar '
             'kemampuan sistem (unsupported, mis. sertifikasi atau senioritas), dan 5 kalimat tidak jelas (ambiguous). Setiap kalimat '
             'diterjemahkan lewat fungsi yang sama dengan tombol Terjemahkan. Sebuah kalimat dihitung tepat bila status dan seluruh '
             'field yang dilabeli (template, jenis hard/soft, kode shift, angka batas, periode, tanggal, hari, personel) cocok.'
             % (u5j['jumlah_kalimat'] if u5j else 40))
    sken6 = ('<b>Skenario.</b> %d kasus uji otomatis mengirim permintaan ke aplikasi (Flask test client) dan membandingkan '
             'responsnya dengan hasil yang diharapkan: login dan hak akses, pengguna, pola kerja, personel, aturan bawaan dan '
             'tambahan, penyusunan roster, dan arsip bulanan. %d kasus tampilan (navigasi, HP, impor Excel, filter, panel detail, '
             'unduh PPT/Excel, teks bebas) dicantumkan sebagai kasus manual untuk diisi saat uji langsung di browser.' % (len(auto6), man6))
    sken_sus = ('Kuesioner SUS standar 10 pernyataan (Brooke, 1996) dengan skala 1 sampai 5. File '
                '<font face="Courier">kuesioner_SUS.xlsx</font> berisi lembar kuesioner yang bisa dicetak dan sheet rekap yang '
                'menghitung skor SUS (0 sampai 100) dan kategori otomatis. Skor rata-rata di atas 68 tergolong layak. '
                'Disarankan minimal 10 responden, campuran admin dan pengguna.')
    ulang = ('Dari folder proyek: <font face="Courier">python pengujian/jalankan_semua.py</font> menjalankan Uji 1 sampai 4 dan 6 '
             'lalu membuat laporan ini. Uji 5 dijalankan terpisah dengan <font face="Courier">python pengujian/uji_5_freetext.py</font> '
             'karena memanggil Claude API. Setiap skrip punya opsi --runs, --ni, dan lainnya (lihat --help). '
             'Detail skenario ada di <font face="Courier">pengujian/SKENARIO.md</font>.')

    ctx = dict(tanggal=datetime.now().strftime('%d-%m-%Y %H:%M'), ringkasan=ringkasan, lingkungan=lingkungan,
               u12s=u12s, u12h=u12h, u12soft=u12soft, u3s=u3s, u3w=u3w, u3f=u3f, u4s=u4s, u5s=u5s, u5rows=u5rows,
               u6=u6, fig=fig, sken1=sken1, sken2=sken2, sken3=sken3, kes3=kes3, sken4=sken4, kes4=kes4,
               sken5=sken5, sken6=sken6, sken3b=sken3b, u3bs=u3bs, u3bw=u3bw, u3bf=u3bf, sken_sus=sken_sus, ulang=ulang)

    sheets = [
        ('Ringkasan', ringkasan, 'Ringkasan seluruh pengujian. Detail tiap uji ada di sheet berikutnya.'),
        ('Uji1-2 per pola', u12s, 'Uji 1 dan 2: KMA pada tiga pola kerja bawaan.'),
        ('Uji1 hard per aturan', u12h, 'Total pelanggaran hard per aturan dari seluruh run, plus validasi silang independen.'),
        ('Uji2 soft per aturan', u12soft, 'Rata-rata pelanggaran soft per aturan dan jumlah run tanpa pelanggaran.'),
        ('Uji1-2 per run', u12, ''),
        ('Uji3 ringkasan', u3s, 'Perbandingan lima algoritma pada data berpasangan.'),
        ('Uji3 Friedman', u3f, ''),
        ('Uji3 Wilcoxon', u3w, 'KMA vs tiap pembanding, p-value dikoreksi Holm.'),
        ('Uji3 per run', u3, ''),
        ('Uji3 konvergensi', conv, 'Fitness terbaik rata-rata per iterasi.'),
        ('Uji3b NI400 ringkasan', u3bs, 'Perbandingan ulang dengan 400 iterasi (default aplikasi).'),
        ('Uji3b NI400 Wilcoxon', u3bw, ''),
        ('Uji3b NI400 Friedman', u3bf, ''),
        ('Uji3b NI400 per run', u3b, ''),
        ('Uji4 ringkasan', u4s, 'Skalabilitas KMA, pola 3 shift 24 jam.'),
        ('Uji4 per run', u4, ''),
        ('Uji5 ringkasan', u5s, 'Akurasi penerjemah aturan teks bebas.' if u5s else 'Belum dijalankan: python pengujian/uji_5_freetext.py'),
        ('Uji5 per kalimat', u5rows, ''),
        ('Uji6 black-box', u6, 'Kasus otomatis lewat API dan kasus manual lewat browser.'),
    ]
    sheets = [sh for sh in sheets if sh[1] or not sh[0].startswith('Uji3b')]
    write_excel(sheets, os.path.join(OUT, 'hasil_pengujian.xlsx'))
    write_sus(os.path.join(OUT, 'kuesioner_SUS.xlsx'))
    write_pdf(os.path.join(OUT, 'laporan_pengujian.pdf'), ctx)
    print('Tersimpan di %s: hasil_pengujian.xlsx, laporan_pengujian.pdf, kuesioner_SUS.xlsx' % OUT)


if __name__ == '__main__':
    main()
