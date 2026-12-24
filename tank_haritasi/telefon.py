"""Telefondan (aynı Wi-Fi) erişim: cihaz eşleştirme, eşleşmiş cihaz kaydı, yerel ağ adresleri, simgeler.

Güvenlik modeli:
- Telefon erişimi yalnızca `gui --telefon` ile açılır; aksi halde sunucu 127.0.0.1'e bağlanır.
- Bir telefon, bilgisayardaki arayüzde "Telefon bağla"ya basılınca üretilen tek kullanımlık, 5 dakika geçerli
  QR bağlantısı ya da 6 haneli kodla eşleşir. Yanlış kod 5 kez girilirse kod geçersiz olur.
- Eşleşen telefona uzun, rastgele bir cihaz anahtarı (çerez, HttpOnly) verilir; diskte yalnızca SHA-256 özeti tutulur.
- "Tüm telefonları kaldır" bütün cihaz anahtarlarını geçersiz kılar.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import struct
import threading
import time
import zlib
from datetime import datetime
from pathlib import Path

PAIR_TTL = 300          # saniye
MAX_ATTEMPTS = 5
COOKIE = "th_cihaz"
COOKIE_MAX_AGE = 400 * 24 * 3600


def _h(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def device_label(user_agent: str) -> str:
    ua = user_agent or ""
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"),
                      ("Windows", "Windows")):
        if key in ua:
            return name
    return "Cihaz"


class PhoneAccess:
    def __init__(self, store_path: Path, clock=time.time):
        self.path = Path(store_path)
        self.clock = clock
        self.lock = threading.Lock()
        self.pairing: dict | None = None
        self.devices: list[dict] = []
        if self.path.exists():
            try:
                self.devices = list(json.loads(self.path.read_text(encoding="utf-8")).get("devices", []))
            except (OSError, ValueError):
                self.devices = []

    # -- kalıcı kayıt
    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"devices": self.devices}, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    # -- eşleştirme
    def new_pairing(self) -> dict:
        with self.lock:
            self.pairing = {"key": secrets.token_urlsafe(24), "code": f"{secrets.randbelow(10**6):06d}",
                            "expires": self.clock() + PAIR_TTL, "attempts": 0}
            return {"key": self.pairing["key"], "code": self.pairing["code"], "expires_in": PAIR_TTL}

    def pair(self, *, key: str | None = None, code: str | None = None, user_agent: str = "") -> str | None:
        """Doğruysa yeni cihaz anahtarını döndürür (eşleştirme tüketilir); yanlışsa None."""
        with self.lock:
            p = self.pairing
            if not p or self.clock() > p["expires"]:
                self.pairing = None
                return None
            ok = (key is not None and secrets.compare_digest(str(key), p["key"])) or \
                 (code is not None and secrets.compare_digest(str(code).strip(), p["code"]))
            if not ok:
                if code is not None:
                    p["attempts"] += 1
                    if p["attempts"] >= MAX_ATTEMPTS:
                        self.pairing = None
                return None
            self.pairing = None
            token = secrets.token_urlsafe(32)
            self.devices.append({"id": secrets.token_hex(4), "hash": _h(token), "label": device_label(user_agent),
                                 "paired": datetime.now().strftime("%Y-%m-%d %H:%M")})
            self._save()
            return token

    def check(self, token: str | None) -> bool:
        if not token:
            return False
        digest = _h(token)
        with self.lock:
            return any(secrets.compare_digest(d.get("hash", ""), digest) for d in self.devices)

    def list_devices(self) -> list[dict]:
        with self.lock:
            return [{"id": d["id"], "label": d.get("label", "Cihaz"), "paired": d.get("paired", "")} for d in self.devices]

    def revoke_all(self) -> int:
        with self.lock:
            n = len(self.devices)
            self.devices = []
            self.pairing = None
            self._save()
            return n


# -- yerel ağ adresleri
_addr_cache: tuple[float, list[str]] = (0.0, [])


def lan_addresses() -> list[str]:
    """Bu bilgisayarın yerel ağ (IPv4) adresleri; ilk eleman varsayılan çıkış arayüzü. 30 sn önbelleklenir."""
    global _addr_cache
    now = time.monotonic()
    if now - _addr_cache[0] < 30:
        return list(_addr_cache[1])
    found: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))     # paket gönderilmez; yalnızca yönlendirme seçimi
            found.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in found:
                found.append(ip)
    except OSError:
        pass
    found = [ip for ip in found if not ip.startswith(("127.", "0.", "169.254."))]
    _addr_cache = (now, found)
    return list(found)


def qr_svg_data_uri(text: str) -> str | None:
    try:
        import segno
    except ImportError:
        return None
    return segno.make(text, error="m").svg_data_uri(scale=6, border=2, dark="#0f172a", light="#ffffff")


def qr_terminal(text: str) -> None:
    try:
        import segno
    except ImportError:
        return
    segno.make(text, error="m").terminal(compact=True)


# -- ana ekran simgesi (bağımlılıksız PNG)
_icon_cache: dict[int, bytes] = {}


def icon_png(size: int) -> bytes:
    if size in _icon_cache:
        return _icon_cache[size]
    s = size / 64.0
    circles = [(22, 24, (255, 255, 255)), (42, 24, (250, 204, 21)), (22, 44, (34, 197, 94)), (42, 44, (249, 115, 22))]
    r2 = (7 * s) ** 2
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            px = (37, 99, 235)
            for cx, cy, col in circles:
                if (x + .5 - cx * s) ** 2 + (y + .5 - cy * s) ** 2 <= r2:
                    px = col
                    break
            rows.extend(px)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")
    _icon_cache[size] = png
    return png


MANIFEST = json.dumps({
    "name": "Tank Haritası", "short_name": "Tank Haritası", "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#f3f5fa", "theme_color": "#2563eb", "lang": "tr",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}],
}, ensure_ascii=False)


PAIR_PAGE = r"""<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark"><meta name="theme-color" content="#2563eb">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Tank Haritası">
<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/icon-180.png">
<title>Tank Haritası · Telefon bağla</title>
<style>
:root{--bg:#f3f5fa;--s:#fff;--fg:#0f172a;--mut:#64748b;--line:#e3e8f1;--acc:#2563eb;--bad:#b91c1c}
@media(prefers-color-scheme:dark){:root{--bg:#0b1020;--s:#131a2c;--fg:#e6eaf6;--mut:#97a3bb;--line:#26314b;--acc:#7aa2ff;--bad:#fb7185}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--fg);
font:16px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:20px}
.c{background:var(--s);border:1px solid var(--line);border-radius:18px;padding:24px;max-width:420px;width:100%}
h1{font-size:21px;margin:12px 0 6px}p{margin:6px 0;color:var(--mut)}ol{padding-left:20px;color:var(--mut)}
input{font:inherit;font-size:28px;letter-spacing:.35em;text-align:center;width:100%;padding:12px;border-radius:12px;border:1px solid var(--line);background:var(--bg);color:var(--fg);margin:14px 0 10px}
button{font:inherit;font-weight:600;width:100%;min-height:50px;border:0;border-radius:12px;background:var(--acc);color:#fff}
#msg{min-height:1.5em;color:var(--bad);font-weight:600}
</style></head><body><main class="c">
<svg width="44" height="44" viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="14" fill="#2563eb"/><circle cx="22" cy="24" r="7" fill="#fff"/><circle cx="42" cy="24" r="7" fill="#facc15"/><circle cx="22" cy="44" r="7" fill="#22c55e"/><circle cx="42" cy="44" r="7" fill="#f97316"/></svg>
<h1>Bu telefon henüz bağlı değil</h1>
<ol><li>Bilgisayarda Tank Haritası'nda sağ üstteki <b>Telefon</b> düğmesine basın.</li>
<li>Ekrandaki QR kodu okutun ya da 6 haneli kodu aşağıya yazın.</li></ol>
<p id="note">__NOTE__</p>
<form id="f"><input id="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" placeholder="••••••" aria-label="6 haneli kod" required>
<button>Bağla</button></form><p id="msg" role="alert"></p></main>
<script>
document.getElementById("f").onsubmit=async e=>{e.preventDefault();const m=document.getElementById("msg");m.textContent="";
 try{const r=await fetch("/api/eslestir",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({code:document.getElementById("code").value})});
  const j=await r.json();if(j.ok){location.replace("/");}else{m.textContent=j.message||"Kod geçersiz";}}catch(_){m.textContent="Bilgisayara ulaşılamadı";}};
</script></body></html>"""
