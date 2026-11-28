/* Laporan roster (Executive Summary .pptx + Excel .xlsx) dan impor/ekspor
   personel dari Excel. Semua dibuat di browser, sehingga berjalan sama saja
   saat halaman dilayani Flask di PC maupun statis dari Vercel.
   Pustaka (PptxGenJS, ExcelJS) ada di static/js/vendor dan baru dimuat saat
   dibutuhkan. */
(function () {
  'use strict';

  var VENDOR = '/static/js/vendor/';
  var loaded = {};
  function load(file, globalName) {
    if (window[globalName]) return Promise.resolve(window[globalName]);
    if (!loaded[file]) {
      loaded[file] = new Promise(function (ok, fail) {
        var s = document.createElement('script');
        s.src = VENDOR + file;
        s.onload = function () { ok(window[globalName]); };
        s.onerror = function () { delete loaded[file]; fail(new Error('Gagal memuat ' + file)); };
        document.head.appendChild(s);
      });
    }
    return loaded[file];
  }
  var loadPptx = function () { return load('pptxgen.bundle.js', 'PptxGenJS'); };
  var loadExcel = function () { return load('exceljs.min.js', 'ExcelJS'); };

  /* ── Pembantu umum ─────────────────────────────────────────── */
  var BULAN = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus',
               'September', 'Oktober', 'November', 'Desember'];
  var HARI = ['Min', 'Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab'];
  var ABS = {OFF: 'Libur', LEAVE: 'Cuti', PERMIT: 'Izin', TRAINING: 'Diklat', SICK: 'Sakit'};
  var ABS_CODE = {OFF: 'L', LEAVE: 'CT', PERMIT: 'IZ', TRAINING: 'DK', SICK: 'SK'};
  var ABS_COLOR = {OFF: 'F1F5F9', LEAVE: 'E2E8F0', PERMIT: 'CCFBF1', TRAINING: 'EDE9FE', SICK: 'FFE4E6'};

  function num(n, d) {
    return Number(n || 0).toLocaleString('id-ID', {minimumFractionDigits: d || 0, maximumFractionDigits: d || 0});
  }
  function ym(month) {
    var m = /^(\d{4})-(\d{2})/.exec(month || '');
    return m ? {y: +m[1], m: +m[2]} : null;
  }
  function periodLabel(res) {
    var p = ym(res.month);
    var days = res.stats.days;
    if (!p) return days + ' hari';
    return '1-' + days + ' ' + BULAN[p.m - 1] + ' ' + p.y;
  }
  function monthLabel(res) {
    var p = ym(res.month);
    return p ? BULAN[p.m - 1] + ' ' + p.y : '';
  }
  function dayInfo(res, d) {           // d mulai 1
    var p = ym(res.month);
    if (!p) return {wd: '', weekend: false};
    var dt = new Date(p.y, p.m - 1, d);
    var w = dt.getDay();
    return {wd: HARI[w], weekend: w === 0 || w === 6};
  }
  function hex(c) { return String(c || '#94a3b8').replace('#', '').toUpperCase(); }
  function lightText(bg) {             // teks putih di atas warna gelap
    var h = hex(bg); if (h.length !== 6) return false;
    var r = parseInt(h.substr(0, 2), 16), g = parseInt(h.substr(2, 2), 16), b = parseInt(h.substr(4, 2), 16);
    return (0.299 * r + 0.587 * g + 0.114 * b) < 150;
  }
  function slug(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }
  function save(blob, name) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }

  /* Kode singkat per shift: huruf pertama nama, atau id bila bentrok. */
  function shiftCodes(shifts) {
    var used = {}, out = {};
    shifts.forEach(function (s) {
      var c = (s.name || s.id).trim().charAt(0).toUpperCase();
      if (used[c] || ABS_CODE.OFF === c) c = s.id;
      used[c] = 1; out[s.id] = c;
    });
    return out;
  }

  /* ── Analisis hasil roster (dipakai PPT, Excel, dan halaman Laporan) ─ */
  function analyze(res, opt) {
    opt = opt || {};
    var st = res.stats, C = res.constraints || {};
    var shifts = res.shifts || [];
    var min = C.min_controllers_per_shift || 0, target = C.target_controllers_per_shift || min;
    var sectors = st.sectors && st.sectors.length ? st.sectors : ['UMUM'];
    var slots = 0, okTarget = 0, belowMin = 0, belowTarget = 0, shortDays = [];
    (st.daily_staffing || []).forEach(function (ds) {
      var dayShort = [];
      sectors.forEach(function (sec) {
        var row = (ds.by_sector && ds.by_sector[sec]) || ds;
        shifts.forEach(function (sh) {
          var n = row[sh.id] || 0; slots++;
          if (n >= target) okTarget++;
          else {
            belowTarget++;
            if (n < min) belowMin++;
            dayShort.push((sectors.length > 1 ? sec + ' ' : '') + sh.name + ' ' + n + '/' + target);
          }
        });
      });
      if (dayShort.length) shortDays.push({day: ds.day, items: dayShort});
    });
    var ps = filteredPeople(res, opt.filter);
    var hours = ps.map(function (p) { return p.total_hours || 0; });
    var nights = ps.map(function (p) { return p.night_shifts || 0; });
    var mean = hours.length ? hours.reduce(function (a, b) { return a + b; }, 0) / hours.length : 0;
    var sd = hours.length ? Math.sqrt(hours.reduce(function (a, b) { return a + (b - mean) * (b - mean); }, 0) / hours.length) : 0;
    var abs = {LEAVE: 0, PERMIT: 0, TRAINING: 0, SICK: 0};
    ps.forEach(function (p) {
      abs.LEAVE += p.leave_days || 0; abs.PERMIT += p.permit_days || 0;
      abs.TRAINING += p.training_days || 0; abs.SICK += p.sick_days || 0;
    });
    var workSlots = shifts.reduce(function (a, s) { return a + ((st.shift_distribution || {})[s.id] || 0); }, 0);
    var vdesc = opt.vdesc || {};
    var viol = Object.keys(st.violation_summary || st.violations || {}).map(function (k) {
      var d = vdesc[k] || {};
      var isHard = d.hard != null ? d.hard : (st.hard_keys || []).indexOf(k) >= 0;
      return {key: k, label: d.label || k, hard: isHard, count: (st.violation_summary || st.violations)[k] || 0};
    }).filter(function (v) { return v.count > 0; }).sort(function (a, b) { return b.count - a.count; });
    var A = {
      min: min, target: target, slots: slots, okTarget: okTarget, belowMin: belowMin, belowTarget: belowTarget,
      coverage: slots ? okTarget / slots * 100 : 0, shortDays: shortDays,
      hours: {min: hours.length ? Math.min.apply(null, hours) : 0, max: hours.length ? Math.max.apply(null, hours) : 0, mean: mean, sd: sd},
      nights: {min: nights.length ? Math.min.apply(null, nights) : 0, max: nights.length ? Math.max.apply(null, nights) : 0},
      abs: abs, workSlots: workSlots, viol: viol, people: ps.length, ps: ps,
      filter: opt.filter || null, teamCount: (st.personnel_stats || []).length,
      nightShift: shifts.some(function (s) { return s.is_night; }),
    };
    A.notes = notes(res, A);
    return A;
  }

  /* Personel yang ikut laporan: semua, atau hanya hasil filter di halaman. */
  function filteredPeople(res, f) {
    var all = res.stats.personnel_stats || [];
    if (!f || !f.ids) return all;
    var keep = {}; f.ids.forEach(function (id) { keep[id] = 1; });
    return all.filter(function (p) { return keep[p.id]; });
  }

  function notes(res, A) {
    var st = res.stats, n = [];
    if (A.filter) n.push('Laporan ini memakai filter: ' + A.filter.label + '. Cakupan shift dan pelanggaran tetap dihitung untuk seluruh tim.');
    if (!st.hard_violations) n.push('Semua aturan wajib terpenuhi, roster siap ditinjau dan dipakai.');
    else n.push(num(st.hard_violations) + ' pelanggaran aturan wajib masih ada. Tinjau dan perbaiki sebelum roster dipakai.');
    n.push(num(A.okTarget) + ' dari ' + num(A.slots) + ' slot shift (' + num(A.coverage, 1) + '%) terisi sesuai target ' + A.target +
      ' orang' + (A.belowMin ? ', ' + num(A.belowMin) + ' slot di bawah minimum ' + A.min + ' orang.' : '. Tidak ada slot di bawah minimum.'));
    n.push('Jam kerja per orang berkisar ' + num(A.hours.min) + '-' + num(A.hours.max) + ' jam (rata-rata ' + num(A.hours.mean, 1) +
      ' jam, selisih ' + num(A.hours.max - A.hours.min) + ' jam).');
    if (A.nightShift) n.push('Shift malam per orang berkisar ' + A.nights.min + '-' + A.nights.max + ' kali.');
    var soft = A.viol.filter(function (v) { return !v.hard; });
    if (soft.length) n.push('Preferensi yang paling sering tidak terpenuhi: ' + soft[0].label.toLowerCase() + ' (' + num(soft[0].count) + ').');
    var absTot = A.abs.LEAVE + A.abs.PERMIT + A.abs.TRAINING + A.abs.SICK;
    if (absTot) n.push('Ketidakhadiran terjadwal: ' + num(A.abs.LEAVE) + ' hari cuti, ' + num(A.abs.PERMIT) + ' izin, ' +
      num(A.abs.TRAINING) + ' diklat, ' + num(A.abs.SICK) + ' sakit.');
    if (A.belowTarget) n.push('Tambah personel atau kurangi cuti pada hari yang kekurangan agar seluruh shift mencapai target.');
    return n;
  }

  /* ══════════════════════════════════════════════════════════════
     EXECUTIVE SUMMARY (.pptx)
     ══════════════════════════════════════════════════════════════ */
  var K = {navy: '0B3A4A', ink: '14213D', soft: '5B6577', card: 'EEF5F7', line: 'D6E2E7', brand: '0B7A93',
           orange: 'F47321', aqua: '10B981', yellow: 'F2A600', white: 'FFFFFF', cloud: 'F8FAFC', green: '2E7D32', red: 'C2412D'};
  var FONT = 'Calibri';

  function buildPptx(res, ctx) {
    return loadPptx().then(function (PptxGenJS) {
      var A = analyze(res, ctx), st = res.stats, shifts = res.shifts || [], colors = ctx.colors || {};
      var p = new PptxGenJS();
      p.layout = 'LAYOUT_WIDE';
      p.author = ctx.user || 'AILO Rostering';
      p.company = 'AILO Rostering';
      var period = periodLabel(res);
      p.title = 'Executive Summary Roster ' + period;
      p.theme = {headFontFace: FONT, bodyFontFace: FONT};
      var footer = 'AILO Rostering · Executive Summary · ' + (st.pattern_name || '') + ' · ' + period + (A.filter ? ' · Filter: ' + A.filter.label : '');
      p.defineSlideMaster({
        title: 'CONTENT', background: {color: K.cloud},
        objects: [
          {rect: {x: 0, y: 7.1, w: 13.33, h: 0.4, fill: {color: K.navy}}},
          {text: {text: footer, options: {x: 0.5, y: 7.12, w: 11, h: 0.36, fontFace: FONT, fontSize: 9, color: K.white, valign: 'middle', margin: 0}}},
        ],
        slideNumber: {x: 12.3, y: 7.14, w: 0.6, h: 0.3, fontFace: FONT, fontSize: 9, color: K.white, align: 'right'},
      });
      function T(s, text, o) {
        var base = {fontFace: FONT, color: K.ink, margin: 0, valign: 'top'};
        for (var k in o) base[k] = o[k];
        s.addText(text, base);
      }
      function slide(head, sub) {
        var s = p.addSlide({masterName: 'CONTENT'});
        s.addShape(p.ShapeType.rect, {x: 0.5, y: 0.45, w: 0.09, h: 0.6, fill: {color: K.orange}, line: {color: K.orange, width: 0}});
        T(s, head, {x: 0.75, y: 0.38, w: 12, h: 0.5, fontSize: 26, bold: true, color: K.navy, valign: 'middle'});
        if (sub) T(s, sub, {x: 0.75, y: 0.88, w: 12, h: 0.3, fontSize: 12, color: K.brand, valign: 'middle'});
        return s;
      }
      function card(s, x, y, w, h, value, label, hint, hintColor) {
        s.addShape(p.ShapeType.roundRect, {x: x, y: y, w: w, h: h, fill: {color: K.white}, line: {color: K.line, width: 0.75}, rectRadius: 0.08});
        T(s, label.toUpperCase(), {x: x + 0.18, y: y + 0.14, w: w - 0.36, h: 0.25, fontSize: 9, bold: true, color: K.soft, charSpacing: 1});
        T(s, value, {x: x + 0.18, y: y + 0.4, w: w - 0.36, h: 0.5, fontSize: 22, bold: true, color: K.navy, fit: 'shrink'});
        if (hint) T(s, hint, {x: x + 0.18, y: y + h - 0.38, w: w - 0.36, h: 0.25, fontSize: 9.5, color: hintColor || K.soft});
      }
      function tbl(s, cols, rows, o) {
        var head = cols.map(function (t, i) { return {text: t, options: {bold: true, color: K.white, fill: {color: K.navy}, align: (o.align || [])[i] || 'left'}}; });
        var body = rows.map(function (row, i) {
          return row.map(function (t, j) { return {text: String(t), options: {align: (o.align || [])[j] || 'left', fill: {color: i % 2 ? K.card : K.white}}}; });
        });
        s.addTable([head].concat(body), {x: o.x, y: o.y, w: o.w, colW: o.colW, fontFace: FONT, fontSize: o.fontSize || 10, color: K.ink,
          valign: 'middle', rowH: o.rowH || 0.3, border: {type: 'solid', color: K.line, pt: 0.5}, margin: [0.03, 0.08, 0.03, 0.08]});
      }
      function empty(s, x, y, w, text) { T(s, text || 'Tidak ada data.', {x: x, y: y, w: w, h: 0.4, fontSize: 13, color: K.soft, italic: true}); }
      function barH(s, rows, o) {
        if (!rows.length || rows.every(function (r) { return !r.value; })) return empty(s, o.x, o.y + 0.4, o.w, o.empty);
        var data = rows.slice().reverse();
        s.addChart(p.ChartType.bar, [{name: o.title || 'Nilai', labels: data.map(function (r) { return r.label; }), values: data.map(function (r) { return r.value; })}], {
          x: o.x, y: o.y, w: o.w, h: o.h, barDir: 'bar', chartColors: [o.color || K.brand], barGapWidthPct: 50,
          showValue: true, dataLabelFormatCode: o.fmt || '#,##0', dataLabelFontSize: 9, dataLabelColor: K.ink, dataLabelPosition: 'outEnd',
          catAxisLabelFontSize: o.catSize || 10, catAxisLabelColor: K.ink, catAxisLabelFontFace: FONT, valAxisHidden: true,
          valGridLine: {style: 'none'}, catGridLine: {style: 'none'},
          showTitle: !!o.title, title: o.title, titleFontSize: 12, titleColor: K.navy, titleFontFace: FONT, showLegend: false,
        });
      }
      var shiftColors = shifts.map(function (s) { return hex(colors[s.id]); });

      // 1. Sampul
      (function () {
        var s = p.addSlide();
        s.background = {color: K.navy};
        s.addShape(p.ShapeType.rect, {x: 0, y: 0, w: 0.25, h: 7.5, fill: {color: K.orange}, line: {color: K.orange, width: 0}});
        T(s, 'AILO ROSTERING · PENJADWALAN OTOMATIS', {x: 0.9, y: 1.4, w: 11, h: 0.35, fontSize: 13, bold: true, color: K.orange, charSpacing: 3});
        T(s, 'Executive Summary', {x: 0.9, y: 2.0, w: 11, h: 0.9, fontSize: 44, bold: true, color: K.white});
        T(s, 'Laporan Roster ' + monthLabel(res), {x: 0.9, y: 2.9, w: 11, h: 0.6, fontSize: 26, color: 'C9DDE3'});
        T(s, period, {x: 0.9, y: 3.8, w: 11, h: 0.5, fontSize: 22, bold: true, color: K.white});
        T(s, 'Pola kerja: ' + (st.pattern_name || '-') + ' · Algoritma: ' + (res.algorithm_name || res.algorithm || '-'),
          {x: 0.9, y: 4.3, w: 11, h: 0.4, fontSize: 14, color: 'C9DDE3'});
        T(s, [
          {text: num(A.coverage, 1) + '% slot shift sesuai target', options: {bold: true, color: K.white, breakLine: true}},
          {text: num(A.teamCount) + ' personel · ' + num(st.days) + ' hari · ' + num(st.hard_violations) + ' pelanggaran wajib · ' +
            num(st.soft_violations) + ' pelanggaran preferensi', options: {color: 'C9DDE3'}},
        ], {x: 0.9, y: 5.2, w: 11.5, h: 0.8, fontSize: 16});
        var now = new Date();
        T(s, 'Dibuat otomatis oleh AILO Rostering pada ' + now.getDate() + ' ' + BULAN[now.getMonth()] + ' ' + now.getFullYear() + ' ' +
          String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0') + (ctx.user ? ' oleh ' + ctx.user : ''),
          {x: 0.9, y: 6.7, w: 11.5, h: 0.3, fontSize: 10, italic: true, color: '9FC0CA'});
      })();

      // 2. Ringkasan eksekutif
      (function () {
        var s = slide('Ringkasan eksekutif', st.pattern_name + ' · ' + period);
        var cards = [
          [num(A.people), A.filter ? 'Personel (sesuai filter)' : 'Personel dijadwalkan', A.filter ? 'dari ' + num(A.teamCount) + ' orang' : num(st.days) + ' hari roster'],
          [num(A.coverage, 1) + '%', 'Slot sesuai target', num(A.okTarget) + ' dari ' + num(A.slots) + ' slot', A.coverage >= 95 ? K.green : K.red],
          [num(A.belowMin), 'Slot di bawah minimum', 'minimum ' + A.min + ' orang/shift', A.belowMin ? K.red : K.green],
          [num(st.fitness_pct, 1) + '%', 'Skor kualitas (fitness)', 'makin tinggi makin baik'],
          [num(st.hard_violations), 'Pelanggaran wajib', st.hard_violations ? 'perlu diperbaiki' : 'semua terpenuhi', st.hard_violations ? K.red : K.green],
          [num(st.soft_violations), 'Pelanggaran preferensi', A.viol.filter(function (v) { return !v.hard; }).length + ' jenis'],
          [num(A.hours.mean, 1) + ' jam', 'Rata-rata jam kerja', 'rentang ' + num(A.hours.min) + '-' + num(A.hours.max) + ' jam'],
          [num(A.workSlots), 'Total penugasan shift', num(A.abs.LEAVE + A.abs.PERMIT + A.abs.TRAINING + A.abs.SICK) + ' hari tidak hadir'],
        ];
        cards.forEach(function (c, i) { card(s, 0.5 + (i % 4) * 3.1, 1.4 + Math.floor(i / 4) * 1.45, 2.95, 1.3, c[0], c[1], c[2], c[3]); });
        s.addShape(p.ShapeType.roundRect, {x: 0.5, y: 4.4, w: 12.33, h: 2.5, fill: {color: K.navy}, line: {color: K.navy, width: 0}, rectRadius: 0.08});
        T(s, 'Poin utama', {x: 0.8, y: 4.55, w: 11, h: 0.35, fontSize: 14, bold: true, color: K.orange});
        T(s, A.notes.slice(0, 5).map(function (n) { return {text: n, options: {bullet: true, breakLine: true}}; }),
          {x: 0.8, y: 4.95, w: 11.8, h: 1.85, fontSize: 12.5, color: K.white, paraSpaceAfter: 4, fit: 'shrink'});
      })();

      // 3. Cakupan harian
      (function () {
        var s = slide('Cakupan personel harian', 'Jumlah orang per shift setiap hari · minimum ' + A.min + ' · target ' + A.target);
        var ds = st.daily_staffing || [];
        if (ds.length && shifts.length) {
          s.addChart(p.ChartType.bar, shifts.map(function (sh) {
            return {name: sh.name, labels: ds.map(function (d) { return String(d.day); }), values: ds.map(function (d) { return d[sh.id] || 0; })};
          }), {
            x: 0.5, y: 1.35, w: 8.6, h: 5.55, barDir: 'col', barGrouping: 'clustered', chartColors: shiftColors, barGapWidthPct: 40,
            showLegend: true, legendPos: 't', legendFontSize: 11, legendFontFace: FONT,
            valAxisLabelFontSize: 9, valAxisMinVal: 0, catAxisLabelFontSize: ds.length > 20 ? 8 : 9,
            valGridLine: {color: 'E5E9F0', size: 0.5}, catGridLine: {style: 'none'},
          });
        } else empty(s, 0.5, 1.6, 8.6);
        T(s, 'Hari yang kekurangan', {x: 9.4, y: 1.4, w: 3.45, h: 0.3, fontSize: 13, bold: true, color: K.navy});
        if (A.shortDays.length) {
          tbl(s, ['Tgl', 'Shift (isi/target)'], A.shortDays.slice(0, 13).map(function (d) {
            return [d.day + ' ' + dayInfo(res, d.day).wd, d.items.slice(0, 2).join(', ') + (d.items.length > 2 ? ' +' + (d.items.length - 2) : '')];
          }), {x: 9.4, y: 1.75, w: 3.45, colW: [0.85, 2.6], fontSize: 9, rowH: 0.27});
          if (A.shortDays.length > 13) T(s, '+' + (A.shortDays.length - 13) + ' hari lain, lihat file Excel.', {x: 9.4, y: 6.6, w: 3.45, h: 0.3, fontSize: 9.5, italic: true, color: K.soft});
        } else T(s, 'Semua shift setiap hari sudah mencapai target.', {x: 9.4, y: 1.8, w: 3.45, h: 0.6, fontSize: 12, color: K.green});
      })();

      // 4. Distribusi shift
      (function () {
        var s = slide('Distribusi shift', 'Pembagian jenis shift dan hari tidak bertugas');
        var dist = st.shift_distribution || {};
        var labels = shifts.map(function (x) { return x.name; }), values = shifts.map(function (x) { return dist[x.id] || 0; });
        if (values.some(Boolean)) {
          s.addChart(p.ChartType.doughnut, [{name: 'Shift', labels: labels, values: values}], {
            x: 0.4, y: 1.3, w: 5.2, h: 4.2, holeSize: 58, chartColors: shiftColors, showLegend: true, legendPos: 'b', legendFontSize: 11,
            legendFontFace: FONT, showPercent: true, showValue: false, dataLabelColor: K.white, dataLabelFontSize: 11,
            showTitle: true, title: 'Porsi penugasan per shift', titleFontSize: 12, titleColor: K.navy, titleFontFace: FONT,
          });
        } else empty(s, 0.5, 1.6, 5);
        var rows = shifts.map(function (x) {
          return [x.name, pad(x.start) + '-' + pad(x.end), num(dist[x.id] || 0), num((st.shift_pct || {})[x.id] || 0, 1) + '%'];
        });
        tbl(s, ['Shift', 'Jam', 'Penugasan', 'Porsi'], rows, {x: 6.0, y: 1.4, w: 6.83, colW: [2.2, 1.8, 1.4, 1.43], align: ['left', 'left', 'right', 'right'], fontSize: 11});
        var absRows = ['OFF', 'LEAVE', 'PERMIT', 'TRAINING', 'SICK'].map(function (k) { return [ABS[k], num(dist[k] || 0)]; });
        tbl(s, ['Tidak bertugas', 'Hari-orang'], absRows, {x: 6.0, y: 1.6 + 0.3 * (rows.length + 1), w: 4.2, colW: [2.6, 1.6], align: ['left', 'right'], fontSize: 11});
      })();

      // 5. Beban kerja & keadilan
      (function () {
        var s = slide('Beban kerja & keadilan', 'Rata-rata ' + num(A.hours.mean, 1) + ' jam · simpangan ' + num(A.hours.sd, 1) + ' jam · selisih ' + num(A.hours.max - A.hours.min) + ' jam');
        var ps = A.ps.slice().sort(function (a, b) { return b.total_hours - a.total_hours; });
        var pick = ps.length > 20 ? ps.slice(0, 10).concat(ps.slice(-10)) : ps;
        barH(s, pick.map(function (x) { return {label: x.name, value: x.total_hours}; }),
          {x: 0.5, y: 1.3, w: 6.4, h: 5.6, title: ps.length > 20 ? 'Jam kerja: 10 tertinggi & 10 terendah' : 'Jam kerja per personel', fmt: '0" j"', catSize: pick.length > 14 ? 8 : 10});
        tbl(s, ['Indikator', 'Nilai'], [
          ['Jam kerja terendah', num(A.hours.min) + ' jam'],
          ['Jam kerja tertinggi', num(A.hours.max) + ' jam'],
          ['Rata-rata', num(A.hours.mean, 1) + ' jam'],
          ['Simpangan baku', num(A.hours.sd, 1) + ' jam'],
        ].concat(A.nightShift ? [['Shift malam per orang', A.nights.min + '-' + A.nights.max + ' kali']] : []),
          {x: 7.2, y: 1.4, w: 5.63, colW: [3.2, 2.43], align: ['left', 'right'], fontSize: 11});
        var top = ps.slice(0, 5).map(function (x) { return [x.name, num(x.work_days), num(x.total_hours), num(x.night_shifts)]; });
        T(s, 'Beban tertinggi', {x: 7.2, y: 3.45, w: 5, h: 0.3, fontSize: 12, bold: true, color: K.navy});
        tbl(s, ['Nama', 'Hari', 'Jam', 'Malam'], top, {x: 7.2, y: 3.8, w: 5.63, colW: [2.8, 0.9, 1.0, 0.93], align: ['left', 'right', 'right', 'right'], fontSize: 10});
      })();

      // 6. Pelanggaran aturan
      (function () {
        var s = slide('Kepatuhan aturan', num(st.hard_violations) + ' pelanggaran wajib · ' + num(st.soft_violations) + ' pelanggaran preferensi');
        card(s, 0.5, 1.35, 3, 1.25, num(st.hard_violations), 'Aturan wajib', st.hard_violations ? 'perlu diperbaiki' : 'semua terpenuhi', st.hard_violations ? K.red : K.green);
        card(s, 0.5, 2.75, 3, 1.25, num(st.soft_violations), 'Aturan preferensi', 'dioptimalkan, boleh tidak nol');
        card(s, 0.5, 4.15, 3, 1.25, num(st.fitness_pct, 1) + '%', 'Skor kualitas', 'konvergen di iterasi ' + (res.converged_at != null ? res.converged_at : '-'));
        barH(s, A.viol.slice(0, 8).map(function (v) { return {label: (v.hard ? '[W] ' : '') + v.label, value: v.count}; }),
          {x: 3.8, y: 1.3, w: 9.0, h: 3.4, title: 'Jenis pelanggaran ([W] = wajib)', color: K.orange, catSize: 9, empty: 'Tidak ada pelanggaran.'});
        if (A.viol.length) tbl(s, ['Aturan', 'Jenis', 'Jumlah'], A.viol.slice(0, 6).map(function (v) { return [v.label, v.hard ? 'Wajib' : 'Preferensi', num(v.count)]; }),
          {x: 3.8, y: 4.85, w: 9.03, colW: [6.0, 1.6, 1.43], align: ['left', 'left', 'right'], fontSize: 9.5, rowH: 0.28});
      })();

      // 7. Ketidakhadiran
      (function () {
        var s = slide('Cuti, izin, diklat & sakit', 'Hari tidak bertugas yang sudah ditetapkan sebelum roster disusun');
        card(s, 0.5, 1.35, 2.95, 1.25, num(A.abs.LEAVE), 'Hari cuti');
        card(s, 3.6, 1.35, 2.95, 1.25, num(A.abs.PERMIT), 'Hari izin');
        card(s, 6.7, 1.35, 2.95, 1.25, num(A.abs.TRAINING), 'Hari diklat');
        card(s, 9.8, 1.35, 3.03, 1.25, num(A.abs.SICK), 'Hari sakit');
        var ps = A.ps.map(function (x) {
          return {name: x.name, id: x.id, l: x.leave_days || 0, p: x.permit_days || 0, t: x.training_days || 0, k: x.sick_days || 0};
        }).map(function (x) { x.tot = x.l + x.p + x.t + x.k; return x; }).filter(function (x) { return x.tot; })
          .sort(function (a, b) { return b.tot - a.tot; });
        if (ps.length) tbl(s, ['Nama', 'ID', 'Cuti', 'Izin', 'Diklat', 'Sakit', 'Total'], ps.slice(0, 12).map(function (x) {
          return [x.name, x.id, x.l, x.p, x.t, x.k, x.tot];
        }), {x: 0.5, y: 2.85, w: 12.33, colW: [4.2, 1.6, 1.3, 1.3, 1.3, 1.3, 1.33], align: ['left', 'left', 'right', 'right', 'right', 'right', 'right'], fontSize: 10, rowH: 0.29});
        else empty(s, 0.5, 3.0, 12, 'Tidak ada cuti, izin, diklat, atau sakit pada periode ini.');
      })();

      // 8. Catatan & tindak lanjut
      (function () {
        var s = slide('Catatan & tindak lanjut', 'Dihasilkan otomatis dari hasil roster');
        T(s, A.notes.map(function (n) { return {text: n, options: {bullet: {code: '25A0'}, breakLine: true}}; }),
          {x: 0.6, y: 1.4, w: 12.1, h: 4.6, fontSize: 14, paraSpaceAfter: 8, fit: 'shrink'});
        T(s, 'Definisi: slot shift = satu shift pada satu hari' + (A.people && (st.sectors || []).length > 1 ? ' untuk satu tim' : '') +
          '; aturan wajib harus nol agar roster sah; aturan preferensi dioptimalkan sebaik mungkin; skor kualitas (fitness) merangkum seluruh pelanggaran.',
          {x: 0.6, y: 6.2, w: 12.1, h: 0.7, fontSize: 9.5, italic: true, color: K.soft});
      })();

      // 9. Penutup
      (function () {
        var s = p.addSlide();
        s.background = {color: K.navy};
        T(s, 'Terima kasih', {x: 0.9, y: 2.6, w: 11.5, h: 0.9, fontSize: 40, bold: true, color: K.white});
        T(s, 'Jadwal lengkap per orang tersedia di file Excel laporan roster.', {x: 0.9, y: 3.6, w: 11.5, h: 0.5, fontSize: 16, color: 'C9DDE3'});
        T(s, 'AILO Rostering', {x: 0.9, y: 6.4, w: 11.5, h: 0.4, fontSize: 12, bold: true, color: K.orange});
      })();

      return p.write({outputType: 'blob', compression: true});
    });
  }
  function pad(h) {
    var x = Number(h) % 24; if (Number(h) === 24) x = 24;
    var hh = Math.floor(x), mm = Math.round((x - hh) * 60);
    return String(hh).padStart(2, '0') + ':' + String(mm).padStart(2, '0');
  }

  /* ══════════════════════════════════════════════════════════════
     LAPORAN EXCEL (.xlsx)
     ══════════════════════════════════════════════════════════════ */
  var THIN = {style: 'thin', color: {argb: 'FFD6E2E7'}};
  var BORDER = {top: THIN, left: THIN, bottom: THIN, right: THIN};
  function fill(c) { return {type: 'pattern', pattern: 'solid', fgColor: {argb: 'FF' + hex(c)}}; }
  function headRow(row) {
    row.eachCell(function (c) {
      c.font = {bold: true, color: {argb: 'FFFFFFFF'}}; c.fill = fill(K.navy);
      c.alignment = {vertical: 'middle', horizontal: 'center', wrapText: true}; c.border = BORDER;
    });
    row.height = 22;
  }

  function buildXlsx(res, ctx) {
    return loadExcel().then(function (ExcelJS) {
      var A = analyze(res, ctx), st = res.stats, shifts = res.shifts || [], colors = ctx.colors || {};
      var codes = shiftCodes(shifts), days = st.days;
      var wb = new ExcelJS.Workbook();
      wb.creator = 'AILO Rostering'; wb.created = new Date();

      // Ringkasan
      var ws = wb.addWorksheet('Ringkasan', {views: [{showGridLines: false}]});
      ws.columns = [{width: 34}, {width: 46}];
      ws.addRow(['Laporan Roster ' + monthLabel(res)]).font = {bold: true, size: 16, color: {argb: 'FF' + K.navy}};
      ws.addRow([periodLabel(res) + ' · ' + (st.pattern_name || '')]).font = {color: {argb: 'FF' + K.soft}};
      ws.addRow([]);
      [['Pola kerja', st.pattern_name || '-'],
       ['Periode', periodLabel(res)],
       ['Algoritma', res.algorithm_label || res.algorithm || '-'],
       ['Jumlah personel', A.people],
       ['Slot shift sesuai target', A.okTarget + ' dari ' + A.slots + ' (' + num(A.coverage, 1) + '%)'],
       ['Slot di bawah minimum', A.belowMin],
       ['Pelanggaran wajib', st.hard_violations],
       ['Pelanggaran preferensi', st.soft_violations],
       ['Skor kualitas (fitness)', num(st.fitness_pct, 1) + '%'],
       ['Jam kerja per orang', num(A.hours.min) + '-' + num(A.hours.max) + ' jam (rata-rata ' + num(A.hours.mean, 1) + ')'],
       ['Filter', A.filter ? A.filter.label : 'Tidak ada (semua personel dan status)'],
       ['Dibuat', new Date().toLocaleString('id-ID') + (ctx.user ? ' oleh ' + ctx.user : '')]].forEach(function (r) {
        var row = ws.addRow(r);
        row.getCell(1).font = {bold: true, color: {argb: 'FF' + K.soft}};
        row.eachCell(function (c) { c.border = {bottom: THIN}; c.alignment = {vertical: 'middle', wrapText: true}; });
        row.height = 20;
      });
      ws.addRow([]);
      ws.addRow(['Poin utama']).font = {bold: true, size: 12, color: {argb: 'FF' + K.navy}};
      A.notes.forEach(function (n) {
        var row = ws.addRow(['• ' + n]); ws.mergeCells(row.number, 1, row.number, 2);
        row.getCell(1).alignment = {wrapText: true, vertical: 'top'}; row.height = 32;
      });

      // Roster (grid berwarna)
      var wr = wb.addWorksheet('Roster', {views: [{state: 'frozen', xSplit: 3, ySplit: 2}]});
      var hdr = ['ID', 'Nama', 'Tim'], hdr2 = ['', '', ''];
      for (var d = 1; d <= days; d++) { hdr.push(d); hdr2.push(dayInfo(res, d).wd); }
      var tails = ['Hari kerja', 'Jam kerja'].concat(A.nightShift ? ['Shift malam'] : []).concat(['Libur', 'Cuti/izin/diklat/sakit']);
      hdr = hdr.concat(tails); hdr2 = hdr2.concat(tails.map(function () { return ''; }));
      headRow(wr.addRow(hdr)); headRow(wr.addRow(hdr2));
      wr.mergeCells(1, 1, 2, 1); wr.mergeCells(1, 2, 2, 2); wr.mergeCells(1, 3, 2, 3);
      tails.forEach(function (_, i) { var c = 4 + days + i; wr.mergeCells(1, c, 2, c); });
      for (d = 1; d <= days; d++) {
        if (dayInfo(res, d).weekend) { wr.getRow(1).getCell(3 + d).fill = fill(K.orange); wr.getRow(2).getCell(3 + d).fill = fill(K.orange); }
      }
      var off = {}; ((A.filter && A.filter.off) || []).forEach(function (c) { off[c] = 1; });
      A.ps.forEach(function (pp) {
        var sched = pp.schedule || (res.roster[pp.id] || {}).schedule || [];
        var absent = (pp.leave_days || 0) + (pp.permit_days || 0) + (pp.training_days || 0) + (pp.sick_days || 0);
        var vals = [pp.id, pp.name, pp.sector || ''].concat(sched.map(function (c) { return codes[c] || ABS_CODE[c] || c; }))
          .concat([pp.work_days, pp.total_hours]).concat(A.nightShift ? [pp.night_shifts] : []).concat([pp.off_days, absent]);
        var row = wr.addRow(vals);
        row.eachCell(function (c, col) {
          c.border = BORDER; c.alignment = {vertical: 'middle', horizontal: col <= 3 ? 'left' : 'center'};
        });
        sched.forEach(function (c, i) {
          var cell = row.getCell(4 + i), bg = colors[c] ? hex(colors[c]) : (ABS_COLOR[c] || 'FFFFFF');
          if (off[c]) { cell.font = {color: {argb: 'FFCBD5E1'}, size: 10}; return; }
          cell.fill = fill(bg);
          cell.font = {bold: !!colors[c], color: {argb: colors[c] && lightText(bg) ? 'FFFFFFFF' : 'FF' + K.ink}, size: 10};
        });
      });
      wr.getColumn(1).width = 9; wr.getColumn(2).width = 26; wr.getColumn(3).width = 10;
      for (d = 1; d <= days; d++) wr.getColumn(3 + d).width = 4.2;
      tails.forEach(function (_, i) { wr.getColumn(4 + days + i).width = 11; });
      // Legenda
      wr.addRow([]);
      var lg = wr.addRow(['Keterangan']); lg.getCell(1).font = {bold: true};
      shifts.forEach(function (sh) {
        var r = wr.addRow([codes[sh.id], sh.name + ' (' + pad(sh.start) + '-' + pad(sh.end) + ')']);
        r.getCell(1).fill = fill(colors[sh.id]); r.getCell(1).alignment = {horizontal: 'center'};
        r.getCell(1).font = {bold: true, color: {argb: lightText(colors[sh.id]) ? 'FFFFFFFF' : 'FF' + K.ink}};
      });
      Object.keys(ABS_CODE).forEach(function (k) {
        var r = wr.addRow([ABS_CODE[k], ABS[k]]);
        r.getCell(1).fill = fill(ABS_COLOR[k]); r.getCell(1).alignment = {horizontal: 'center'};
      });

      // Staffing harian
      var wd = wb.addWorksheet('Staffing harian', {views: [{state: 'frozen', ySplit: 1}]});
      var multi = (st.sectors || []).length > 1;
      headRow(wd.addRow(['Tanggal', 'Hari'].concat(shifts.map(function (s) { return s.name; })).concat(['Minimum', 'Target', 'Status'])));
      (st.daily_staffing || []).forEach(function (ds) {
        var vals = shifts.map(function (s) { return ds[s.id] || 0; });
        var short = A.shortDays.filter(function (x) { return x.day === ds.day; })[0];
        var row = wd.addRow([ds.day, dayInfo(res, ds.day).wd].concat(vals)
          .concat([A.min * (multi ? st.sectors.length : 1), A.target * (multi ? st.sectors.length : 1), short ? 'Kurang: ' + short.items.join(', ') : 'Sesuai target']));
        row.eachCell(function (c) { c.border = BORDER; c.alignment = {vertical: 'middle', horizontal: 'center'}; });
        row.getCell(row.cellCount).alignment = {horizontal: 'left'};
        if (short) row.getCell(row.cellCount).font = {color: {argb: 'FF' + K.red}, bold: true};
        shifts.forEach(function (s, i) {
          var n = vals[i] / (multi ? st.sectors.length : 1);
          if (n < A.min) row.getCell(3 + i).fill = fill('FDE2E2');
          else if (n < A.target) row.getCell(3 + i).fill = fill('FFF4D6');
        });
      });
      wd.getColumn(1).width = 9; wd.getColumn(2).width = 7;
      shifts.forEach(function (_, i) { wd.getColumn(3 + i).width = 12; });
      wd.getColumn(3 + shifts.length).width = 10; wd.getColumn(4 + shifts.length).width = 9; wd.getColumn(5 + shifts.length).width = 48;

      // Statistik personel
      var wp = wb.addWorksheet('Statistik personel', {views: [{state: 'frozen', ySplit: 1}]});
      var ph = ['ID', 'Nama', 'Tim', 'Hari kerja', 'Jam kerja'].concat(shifts.map(function (s) { return s.name; }))
        .concat(A.nightShift ? ['Shift malam'] : []).concat(['Libur', 'Cuti', 'Izin', 'Diklat', 'Sakit', 'Pelanggaran']);
      headRow(wp.addRow(ph));
      A.ps.forEach(function (pp) {
        var v = pp.violations || {}, vt = Object.keys(v).reduce(function (a, k) { return a + (v[k] || 0); }, 0);
        var row = wp.addRow([pp.id, pp.name, pp.sector || '', pp.work_days, pp.total_hours]
          .concat(shifts.map(function (s) { return (pp.shift_dist || {})[s.id] || 0; }))
          .concat(A.nightShift ? [pp.night_shifts] : [])
          .concat([pp.off_days, pp.leave_days || 0, pp.permit_days || 0, pp.training_days || 0, pp.sick_days || 0, vt]));
        row.eachCell(function (c, col) { c.border = BORDER; c.alignment = {horizontal: col <= 3 ? 'left' : 'center'}; });
      });
      wp.columns.forEach(function (c, i) { c.width = i === 1 ? 26 : (i === 0 || i === 2 ? 10 : 11); });
      wp.autoFilter = {from: {row: 1, column: 1}, to: {row: 1, column: ph.length}};

      // Pelanggaran
      var wv = wb.addWorksheet('Pelanggaran');
      headRow(wv.addRow(['Aturan', 'Jenis', 'Jumlah', 'Kode']));
      var vs = Object.keys(st.violation_summary || {}).map(function (k) {
        var dd = (ctx.vdesc || {})[k] || {};
        return [dd.label || k, (dd.hard != null ? dd.hard : (st.hard_keys || []).indexOf(k) >= 0) ? 'Wajib' : 'Preferensi', st.violation_summary[k] || 0, k];
      }).sort(function (a, b) { return b[2] - a[2]; });
      vs.forEach(function (r) {
        var row = wv.addRow(r);
        row.eachCell(function (c) { c.border = BORDER; });
        if (r[2] && r[1] === 'Wajib') row.getCell(3).font = {bold: true, color: {argb: 'FF' + K.red}};
      });
      wv.getColumn(1).width = 52; wv.getColumn(2).width = 12; wv.getColumn(3).width = 10; wv.getColumn(4).width = 18;

      return wb.xlsx.writeBuffer().then(function (buf) {
        return new Blob([buf], {type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
      });
    });
  }

  function fileBase(res) {
    return 'roster-' + (res.month || 'periode') + '-' + (slug(res.stats.pattern_name) || 'pola');
  }

  /* ══════════════════════════════════════════════════════════════
     IMPOR / EKSPOR PERSONEL
     ══════════════════════════════════════════════════════════════ */
  var COLS = [
    {key: 'id', label: 'ID', alias: ['id', 'kode', 'nip', 'no', 'nomor']},
    {key: 'name', label: 'Nama', alias: ['nama', 'name', 'nama lengkap']},
    {key: 'sector', label: 'Tim', alias: ['tim', 'team', 'sektor', 'sector', 'unit', 'bagian']},
    {key: 'leave_days', label: 'Cuti', alias: ['cuti', 'leave', 'tanggal cuti', 'cuti (tgl)']},
    {key: 'permit_days', label: 'Izin', alias: ['izin', 'ijin', 'permit', 'tanggal izin', 'izin (tgl)']},
    {key: 'training_days', label: 'Diklat', alias: ['diklat', 'pelatihan', 'training', 'tanggal diklat', 'diklat (tgl)']},
    {key: 'sick_days', label: 'Sakit', alias: ['sakit', 'sick', 'tanggal sakit', 'sakit (tgl)']},
  ];
  function norm(s) { return String(s == null ? '' : s).trim().toLowerCase().replace(/\s+/g, ' '); }

  /* "5,6,7" / "5-7" / "5 s/d 7" / 5 → [5,6,7] */
  function parseDays(v, maxDay) {
    if (v == null || v === '') return {days: [], bad: []};
    if (typeof v === 'object' && v.richText) v = v.richText.map(function (t) { return t.text; }).join('');
    if (v instanceof Date) v = v.getDate();
    var out = [], bad = [];
    String(v).replace(/s\/d|sd|sampai|hingga|–|—/gi, '-').replace(/\s*-\s*/g, '-').split(/[,;\s]+/).forEach(function (part) {
      part = part.trim(); if (!part) return;
      var m = /^(\d{1,2})-(\d{1,2})$/.exec(part);
      if (m) {
        var a = +m[1], b = +m[2];
        if (a > b || a < 1 || b > maxDay) { bad.push(part); return; }
        for (var i = a; i <= b; i++) out.push(i);
      } else if (/^\d{1,2}$/.test(part) && +part >= 1 && +part <= maxDay) out.push(+part);
      else bad.push(part);
    });
    out = out.filter(function (x, i) { return out.indexOf(x) === i; }).sort(function (a, b) { return a - b; });
    return {days: out, bad: bad};
  }

  function cellText(v) {
    if (v == null) return '';
    if (typeof v === 'object') {
      if (v.richText) return v.richText.map(function (t) { return t.text; }).join('');
      if (v.text != null) return String(v.text);
      if (v.result != null) return String(v.result);
      if (v instanceof Date) return String(v.getDate());
    }
    return String(v);
  }

  function rowsToPersonnel(rows, maxDay) {
    var hi = -1, map = {};
    for (var r = 0; r < Math.min(rows.length, 15); r++) {
      var m = {};
      (rows[r] || []).forEach(function (h, i) {
        var n = norm(cellText(h));
        COLS.forEach(function (c) { if (c.alias.indexOf(n) >= 0 && m[c.key] == null) m[c.key] = i; });
      });
      if (m.name != null) { hi = r; map = m; break; }
    }
    if (hi < 0) return {error: 'Kolom "Nama" tidak ditemukan. Pakai template agar judul kolom sesuai.'};
    var people = [], warn = [], seen = {};
    rows.slice(hi + 1).forEach(function (row, i) {
      row = row || [];
      var get = function (k) { return map[k] == null ? '' : row[map[k]]; };
      var name = cellText(get('name')).trim(), id = cellText(get('id')).trim();
      if (!name && !id) return;
      var line = hi + i + 2;
      if (!name) { warn.push('Baris ' + line + ': nama kosong, dilewati.'); return; }
      var p = {id: id, name: name, sector: (cellText(get('sector')).trim() || 'UMUM').toUpperCase()};
      ['leave_days', 'permit_days', 'training_days', 'sick_days'].forEach(function (k) {
        var r = parseDays(get(k), maxDay);
        p[k] = r.days;
        if (r.bad.length) warn.push('Baris ' + line + ' (' + name + '): tanggal ' + r.bad.join(', ') + ' diabaikan.');
      });
      if (id && seen[id.toLowerCase()]) { warn.push('Baris ' + line + ': ID ' + id + ' dobel, diberi ID baru.'); p.id = ''; }
      if (p.id) seen[p.id.toLowerCase()] = 1;
      people.push(p);
    });
    if (!people.length) return {error: 'Tidak ada baris personel yang terbaca di bawah judul kolom.'};
    return {people: people, warn: warn};
  }

  function parseCsv(text) {
    var sep = (text.split('\n')[0].match(/;/g) || []).length > (text.split('\n')[0].match(/,/g) || []).length ? ';' : ',';
    var rows = [], row = [], cur = '', q = false;
    for (var i = 0; i < text.length; i++) {
      var ch = text[i];
      if (q) {
        if (ch === '"' && text[i + 1] === '"') { cur += '"'; i++; }
        else if (ch === '"') q = false; else cur += ch;
      } else if (ch === '"') q = true;
      else if (ch === sep) { row.push(cur); cur = ''; }
      else if (ch === '\n' || ch === '\r') {
        if (ch === '\r' && text[i + 1] === '\n') i++;
        row.push(cur); rows.push(row); row = []; cur = '';
      } else cur += ch;
    }
    if (cur || row.length) { row.push(cur); rows.push(row); }
    return rows;
  }

  function readPersonnelFile(file, maxDay) {
    var name = (file.name || '').toLowerCase();
    if (/\.csv$/.test(name)) {
      return file.text().then(function (t) { return rowsToPersonnel(parseCsv(t.replace(/^﻿/, '')), maxDay); });
    }
    if (/\.xls$/.test(name)) return Promise.resolve({error: 'Format .xls lama belum didukung. Simpan ulang sebagai .xlsx atau .csv.'});
    return loadExcel().then(function (ExcelJS) {
      return file.arrayBuffer().then(function (buf) {
        var wb = new ExcelJS.Workbook();
        return wb.xlsx.load(buf).then(function () {
          var ws = wb.worksheets.filter(function (w) { return /personel|anggota|pegawai/i.test(w.name); })[0] || wb.worksheets[0];
          if (!ws) return {error: 'File tidak berisi sheet.'};
          var rows = [];
          ws.eachRow({includeEmpty: true}, function (row, n) {
            var vals = row.values.slice(1);
            rows[n - 1] = vals.map(function (v) { return v && v.result != null ? v.result : v; });
          });
          for (var i = 0; i < rows.length; i++) rows[i] = rows[i] || [];
          return rowsToPersonnel(rows, maxDay);
        });
      });
    });
  }

  function personnelWorkbook(people, withGuide) {
    return loadExcel().then(function (ExcelJS) {
      var wb = new ExcelJS.Workbook();
      var ws = wb.addWorksheet('Personel', {views: [{state: 'frozen', ySplit: 1}]});
      ws.columns = COLS.map(function (c) { return {header: c.label, key: c.key, width: c.key === 'name' ? 28 : (c.key === 'id' || c.key === 'sector' ? 12 : 16)}; });
      headRow(ws.getRow(1));
      people.forEach(function (p) {
        var r = {id: p.id, name: p.name, sector: p.sector || 'UMUM'};
        ['leave_days', 'permit_days', 'training_days', 'sick_days'].forEach(function (k) { r[k] = (p[k] || []).join(','); });
        var row = ws.addRow(r);
        row.eachCell({includeEmpty: true}, function (c) { c.border = BORDER; c.numFmt = '@'; });
      });
      for (var i = 2; i <= Math.max(people.length + 1, 200); i++) {
        ['D', 'E', 'F', 'G'].forEach(function (col) { ws.getCell(col + i).numFmt = '@'; });
      }
      if (withGuide) {
        var g = wb.addWorksheet('Petunjuk', {views: [{showGridLines: false}]});
        g.getColumn(1).width = 100;
        ['Cara mengisi template personel', '',
         '1. Isi satu baris untuk satu orang di sheet "Personel". Judul kolom jangan diubah.',
         '2. ID boleh dikosongkan, sistem akan membuatnya otomatis (P01, P02, ...).',
         '3. Tim boleh dikosongkan bila semua orang berada di satu tim (otomatis UMUM).',
         '4. Cuti, Izin, Diklat, Sakit diisi tanggal pada bulan roster, misalnya 5,6,7 atau 5-7 atau 3,10-12.',
         '5. Simpan sebagai .xlsx (atau .csv), lalu buka menu Personel > Impor Excel > Pilih file.',
         '6. Periksa pratinjau, lalu pilih "Ganti semua personel" atau "Tambahkan ke daftar".'].forEach(function (t, i) {
          var r = g.addRow([t]);
          if (i === 0) r.font = {bold: true, size: 14, color: {argb: 'FF' + K.navy}};
        });
      }
      return wb.xlsx.writeBuffer().then(function (buf) {
        return new Blob([buf], {type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
      });
    });
  }

  window.RosterReport = {
    analyze: analyze,
    pptx: function (res, ctx) { return buildPptx(res, ctx).then(function (b) { save(b, fileBase(res) + '-executive-summary.pptx'); }); },
    xlsx: function (res, ctx) { return buildXlsx(res, ctx).then(function (b) { save(b, fileBase(res) + '.xlsx'); }); },
    readPersonnel: readPersonnelFile,
    parseDays: parseDays,
    personnelTemplate: function () {
      return personnelWorkbook([
        {id: 'P01', name: 'Contoh Nama Satu', sector: 'UMUM', leave_days: [5, 6, 7], permit_days: [], training_days: [], sick_days: []},
        {id: 'P02', name: 'Contoh Nama Dua', sector: 'UMUM', leave_days: [], permit_days: [15], training_days: [20, 21], sick_days: []},
        {id: '', name: 'Contoh Tanpa ID', sector: '', leave_days: [], permit_days: [], training_days: [], sick_days: []},
      ], true).then(function (b) { save(b, 'template-personel.xlsx'); });
    },
    personnelExport: function (people, month) {
      return personnelWorkbook(people, false).then(function (b) { save(b, 'personel-' + (month || 'roster') + '.xlsx'); });
    },
  };
})();
