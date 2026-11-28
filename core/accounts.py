"""
Akun pengguna, peran, dan reset password.

- Tidak ada registrasi publik: akun hanya dibuat oleh admin.
- Password disimpan sebagai hash (werkzeug.security), tidak pernah teks asli.
- Akun pertama (admin) dibuat otomatis dari ADMIN_USERNAME / ADMIN_PASSWORD
  di .env bila belum ada akun sama sekali.
- Lupa password:
    * bila SMTP dikonfigurasi -> link reset dikirim ke email pengguna
    * bila tidak (atau email gagal / pengguna tak punya email) -> permintaan
      masuk ke halaman Kelola Pengguna, admin membuatkan link reset.
  Link reset berlaku sekali pakai dan kedaluwarsa (default 24 jam). Yang
  disimpan hanya hash token-nya.

Data disimpan di file JSON (USERS_FILE, default users.json).
"""

import hashlib
import json
import os
import re
import secrets
import smtplib
import threading
import time
import uuid
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Tuple

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ('admin', 'user')
ROLE_LABEL = {'admin': 'Admin', 'user': 'Pengguna'}
MIN_PASSWORD = 8
RESET_TTL_HOURS = 24
_USERNAME_RE = re.compile(r'^[A-Za-z0-9._-]{3,40}$')
_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class AccountError(ValueError):
    """Input akun tidak valid."""


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def check_password_strength(pw: str):
    if not pw or len(pw) < MIN_PASSWORD:
        raise AccountError('Password minimal %d karakter.' % MIN_PASSWORD)
    if pw.isdigit() or pw.isalpha():
        raise AccountError('Password harus berisi kombinasi huruf dan angka.')


def public_user(u: Dict[str, Any]) -> Dict[str, Any]:
    """Data pengguna yang aman dikirim ke browser (tanpa hash password)."""
    return {k: u.get(k) for k in ('id', 'username', 'name', 'email', 'role',
                                  'active', 'created_at', 'last_login')}


class UserStore:

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()

    # -- file ---------------------------------------------------------
    def _read(self) -> Dict[str, Any]:
        if not os.path.exists(self.path):
            return {'users': [], 'reset_requests': [], 'reset_tokens': []}
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        data.setdefault('users', [])
        data.setdefault('reset_requests', [])
        data.setdefault('reset_tokens', [])
        return data

    def _write(self, data: Dict[str, Any]):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # -- bootstrap ----------------------------------------------------
    def ensure_bootstrap_admin(self, username: str, password: str, name: str = 'Administrator'):
        """Buat admin pertama dari .env bila belum ada akun sama sekali."""
        if not username or not password:
            return
        with self._lock:
            data = self._read()
            if data['users']:
                return
            data['users'].append({
                'id': uuid.uuid4().hex[:10], 'username': username, 'name': name,
                'email': '', 'role': 'admin', 'active': True,
                'password_hash': generate_password_hash(password),
                'created_at': _now(), 'last_login': None,
            })
            self._write(data)

    # -- query --------------------------------------------------------
    def list_users(self) -> List[Dict[str, Any]]:
        return [public_user(u) for u in self._read()['users']]

    def get(self, uid: str) -> Optional[Dict[str, Any]]:
        return next((u for u in self._read()['users'] if u['id'] == uid), None)

    def find(self, login: str) -> Optional[Dict[str, Any]]:
        login = (login or '').strip().lower()
        if not login:
            return None
        for u in self._read()['users']:
            if u['username'].lower() == login or (u.get('email') or '').lower() == login:
                return u
        return None

    # -- login --------------------------------------------------------
    def authenticate(self, login: str, password: str) -> Optional[Dict[str, Any]]:
        u = self.find(login)
        if not u or not u.get('active'):
            # tetap hitung hash agar waktu respons tidak membocorkan
            # apakah username terdaftar
            check_password_hash(generate_password_hash('x'), password or '')
            return None
        if not check_password_hash(u['password_hash'], password or ''):
            return None
        with self._lock:
            data = self._read()
            for x in data['users']:
                if x['id'] == u['id']:
                    x['last_login'] = _now()
            self._write(data)
        return u

    # -- kelola akun (admin) -----------------------------------------
    def create(self, username: str, name: str, email: str, role: str,
               password: str) -> Dict[str, Any]:
        username = (username or '').strip()
        email = (email or '').strip()
        if not _USERNAME_RE.match(username):
            raise AccountError('Username 3-40 karakter: huruf, angka, titik, minus, garis bawah.')
        if email and not _EMAIL_RE.match(email):
            raise AccountError('Format email tidak valid.')
        if role not in ROLES:
            raise AccountError('Peran tidak dikenal.')
        check_password_strength(password)
        with self._lock:
            data = self._read()
            for u in data['users']:
                if u['username'].lower() == username.lower():
                    raise AccountError('Username sudah dipakai.')
                if email and (u.get('email') or '').lower() == email.lower():
                    raise AccountError('Email sudah dipakai akun lain.')
            user = {
                'id': uuid.uuid4().hex[:10], 'username': username,
                'name': (name or username).strip(), 'email': email,
                'role': role, 'active': True,
                'password_hash': generate_password_hash(password),
                'created_at': _now(), 'last_login': None,
            }
            data['users'].append(user)
            self._write(data)
        return public_user(user)

    def update(self, uid: str, actor_id: str, **changes) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            u = next((x for x in data['users'] if x['id'] == uid), None)
            if not u:
                raise AccountError('Pengguna tidak ditemukan.')
            if 'name' in changes and changes['name'] is not None:
                u['name'] = str(changes['name']).strip() or u['username']
            if 'email' in changes and changes['email'] is not None:
                email = str(changes['email']).strip()
                if email and not _EMAIL_RE.match(email):
                    raise AccountError('Format email tidak valid.')
                if email and any((x.get('email') or '').lower() == email.lower()
                                 and x['id'] != uid for x in data['users']):
                    raise AccountError('Email sudah dipakai akun lain.')
                u['email'] = email
            if 'role' in changes and changes['role'] is not None:
                if changes['role'] not in ROLES:
                    raise AccountError('Peran tidak dikenal.')
                u['role'] = changes['role']
            if 'active' in changes and changes['active'] is not None:
                u['active'] = bool(changes['active'])
            if 'password' in changes and changes['password']:
                check_password_strength(changes['password'])
                u['password_hash'] = generate_password_hash(changes['password'])

            # Jangan sampai tidak ada admin aktif sama sekali
            if not any(x['role'] == 'admin' and x.get('active') for x in data['users']):
                raise AccountError('Harus ada minimal satu admin aktif.')
            if uid == actor_id and (not u.get('active') or u['role'] != 'admin'):
                raise AccountError('Kamu tidak bisa menonaktifkan atau menurunkan peran akunmu sendiri.')
            self._write(data)
            return public_user(u)

    def delete(self, uid: str, actor_id: str):
        if uid == actor_id:
            raise AccountError('Kamu tidak bisa menghapus akunmu sendiri.')
        with self._lock:
            data = self._read()
            keep = [u for u in data['users'] if u['id'] != uid]
            if len(keep) == len(data['users']):
                raise AccountError('Pengguna tidak ditemukan.')
            if not any(x['role'] == 'admin' and x.get('active') for x in keep):
                raise AccountError('Harus ada minimal satu admin aktif.')
            data['users'] = keep
            data['reset_tokens'] = [t for t in data['reset_tokens'] if t['user_id'] != uid]
            data['reset_requests'] = [r for r in data['reset_requests'] if r['user_id'] != uid]
            self._write(data)

    # -- reset password ----------------------------------------------
    def create_reset_token(self, uid: str, ttl_hours: int = RESET_TTL_HOURS) -> str:
        """Buat token reset sekali pakai. Token lama milik pengguna dibatalkan."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            data = self._read()
            if not any(u['id'] == uid for u in data['users']):
                raise AccountError('Pengguna tidak ditemukan.')
            now = time.time()
            data['reset_tokens'] = [t for t in data['reset_tokens']
                                    if t['user_id'] != uid and t['expires'] > now]
            data['reset_tokens'].append({'hash': _hash_token(token), 'user_id': uid,
                                         'expires': now + ttl_hours * 3600})
            self._write(data)
        return token

    def token_user(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        h = _hash_token(token)
        data = self._read()
        t = next((t for t in data['reset_tokens'] if t['hash'] == h), None)
        if not t or t['expires'] < time.time():
            return None
        u = next((u for u in data['users'] if u['id'] == t['user_id']), None)
        return u if u and u.get('active') else None

    def reset_with_token(self, token: str, password: str) -> Dict[str, Any]:
        check_password_strength(password)
        with self._lock:
            u = self.token_user(token)
            if not u:
                raise AccountError('Link reset tidak valid atau sudah kedaluwarsa.')
            data = self._read()
            for x in data['users']:
                if x['id'] == u['id']:
                    x['password_hash'] = generate_password_hash(password)
            h = _hash_token(token)
            data['reset_tokens'] = [t for t in data['reset_tokens'] if t['hash'] != h]
            for r in data['reset_requests']:
                if r['user_id'] == u['id'] and r['status'] == 'pending':
                    r['status'] = 'done'
                    r['resolved_at'] = _now()
            self._write(data)
            return public_user(u)

    def add_reset_request(self, uid: str, note: str = ''):
        with self._lock:
            data = self._read()
            # satu permintaan tertunda per pengguna sudah cukup
            for r in data['reset_requests']:
                if r['user_id'] == uid and r['status'] == 'pending':
                    r['requested_at'] = _now()
                    self._write(data)
                    return
            data['reset_requests'].append({'id': uuid.uuid4().hex[:8], 'user_id': uid,
                                           'status': 'pending', 'note': note,
                                           'requested_at': _now()})
            self._write(data)

    def pending_requests(self) -> List[Dict[str, Any]]:
        data = self._read()
        users = {u['id']: u for u in data['users']}
        out = []
        for r in data['reset_requests']:
            if r['status'] != 'pending' or r['user_id'] not in users:
                continue
            u = users[r['user_id']]
            out.append({**r, 'username': u['username'], 'name': u['name'],
                        'email': u.get('email', '')})
        return out

    def dismiss_request(self, rid: str):
        with self._lock:
            data = self._read()
            for r in data['reset_requests']:
                if r['id'] == rid:
                    r['status'] = 'dismissed'
                    r['resolved_at'] = _now()
            self._write(data)


# ==================================================================
# EMAIL (opsional)
# ==================================================================

def smtp_configured() -> bool:
    return bool(os.environ.get('SMTP_HOST') and os.environ.get('SMTP_FROM'))


def send_reset_email(to_addr: str, name: str, link: str) -> Tuple[bool, str]:
    """Kirim link reset lewat SMTP. Mengembalikan (berhasil, pesan galat)."""
    if not smtp_configured():
        return False, 'SMTP belum dikonfigurasi'
    msg = EmailMessage()
    msg['Subject'] = 'Reset password - AILO Rostering'
    msg['From'] = os.environ['SMTP_FROM']
    msg['To'] = to_addr
    msg.set_content(
        'Halo %s,\n\n'
        'Kami menerima permintaan untuk mengatur ulang password akun AILO Rostering kamu.\n'
        'Buka link berikut untuk membuat password baru (berlaku %d jam, sekali pakai):\n\n'
        '%s\n\n'
        'Abaikan email ini bila kamu tidak meminta reset password.\n'
        % (name, RESET_TTL_HOURS, link))
    host = os.environ['SMTP_HOST']
    port = int(os.environ.get('SMTP_PORT') or 587)
    user = os.environ.get('SMTP_USERNAME') or ''
    pw = os.environ.get('SMTP_PASSWORD') or ''
    use_ssl = (os.environ.get('SMTP_SSL') or '').lower() in ('1', 'true', 'yes')
    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.starttls()
        with server:
            if user:
                server.login(user, pw)
            server.send_message(msg)
        return True, ''
    except Exception as e:      # jaringan / autentikasi SMTP
        return False, str(e)
