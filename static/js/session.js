/* Sesi pengguna di sisi browser.
   Dipakai saat halaman dilayani statis dari Vercel maupun oleh Flask di PC.
   - <body data-auth="user|admin"> : halaman wajib login (admin: khusus admin)
   - [data-role="admin"]          : elemen yang hanya tampil untuk admin
   - [data-in-href][data-in-text] : tautan yang berubah bila sudah login
   Bila backend di PC tidak terjangkau, tampil pesan "server tidak aktif". */
(function () {
  var ROLE = {admin: 'Admin', user: 'Pengguna'};
  var root = document.documentElement;

  function need() { return (document.body && document.body.getAttribute('data-auth')) || ''; }
  function reveal() { root.classList.remove('auth-pending'); }
  function toLogin() {
    location.replace('/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash));
  }

  function showOffline() {
    reveal();
    if (document.getElementById('srv-off')) return;
    var b = document.createElement('div');
    b.id = 'srv-off'; b.className = 'srv-off'; b.setAttribute('role', 'alert');
    b.innerHTML = (window.Icons ? Icons.svg('circle-alert', 18) : '') +
      '<span><b>Server penjadwalan sedang tidak aktif.</b> Coba lagi sebentar lagi atau hubungi admin.</span>' +
      '<button type="button">Coba lagi</button>';
    b.querySelector('button').onclick = function () { location.reload(); };
    document.body.insertBefore(b, document.body.firstChild);
  }

  function apply(u) {
    window.Session.user = u;
    document.body.classList.toggle('is-signed-in', !!u);
    document.querySelectorAll('[data-role="admin"]').forEach(function (el) {
      el.hidden = !(u && u.role === 'admin');
    });
    document.querySelectorAll('[data-in-href]').forEach(function (a) {
      if (!u) return;
      a.setAttribute('href', a.getAttribute('data-in-href'));
      if (a.getAttribute('data-in-text')) a.textContent = a.getAttribute('data-in-text');
    });
    var chip = document.getElementById('user-chip');
    if (chip && u) {
      var nm = u.name || u.username;
      document.getElementById('uc-av').textContent = (nm || '?').charAt(0).toUpperCase();
      document.getElementById('uc-nm').textContent = nm;
      document.getElementById('uc-rl').textContent = ROLE[u.role] || u.role;
      chip.title = u.username;
      chip.hidden = false;
    }
    reveal();
  }

  function check() {
    var timer;
    var timeout = new Promise(function (_, rej) { timer = setTimeout(function () { rej(new Error('timeout')); }, 15000); });
    var req = fetch('/api/auth/me', {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
      .then(function (r) {
        var isJson = (r.headers.get('content-type') || '').indexOf('application/json') >= 0;
        if (r.status === 401 && isJson) {
          if (need()) { toLogin(); return new Promise(function () {}); }
          apply(null); return null;
        }
        if (!r.ok || !isJson) throw new Error('offline');
        return r.json().then(function (d) {
          var u = d.user;
          if (need() === 'admin' && (!u || u.role !== 'admin')) { location.replace('/app'); return new Promise(function () {}); }
          apply(u); return u;
        });
      });
    return Promise.race([req, timeout])
      .catch(function () { showOffline(); return null; })
      .finally(function () { clearTimeout(timer); });
  }

  window.Session = {user: null, offline: showOffline, ready: null};
  function start() { window.Session.ready = check(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  /* Pembantu untuk pesan galat jaringan di halaman lain */
  window.Session.isOffline = function (err, res) {
    if (err) return true;
    if (!res) return false;
    var ct = res.headers.get('content-type') || '';
    return res.status >= 502 || ct.indexOf('application/json') < 0;
  };
})();
