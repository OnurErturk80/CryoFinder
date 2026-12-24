"""Yerel tarayıcı arayüzü. Varsayılan olarak yalnızca 127.0.0.1'e bağlanır; oturum anahtarı, Host/Origin denetimi ve
JSON-only POST ile başka web sitelerinin (CSRF / DNS rebinding) bu arayüzü kullanması engellenir.

Telefon erişimi (`phone` verilirse) açıkken sunucu yerel ağa da açılır. Bu bilgisayardan (127.0.0.1) gelen istekler
eskisi gibi çalışır; başka cihazlardan gelen her istek ayrıca eşleşmiş cihaz çerezi ister (bkz. telefon.py).
Telefondan programı kapatma ve telefon eşleştirme/kaldırma yapılamaz."""
from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, urlparse

from .page import PAGE
from .service import EditService
from . import telefon
from .telefon import COOKIE, COOKIE_MAX_AGE, MANIFEST, PAIR_PAGE, PhoneAccess

MAX_BODY = 64 * 1024
LOCAL_PEERS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
PUBLIC_ASSETS = {"/manifest.webmanifest": "application/manifest+json", "/icon-180.png": "image/png",
                 "/icon-192.png": "image/png", "/icon-512.png": "image/png"}


def is_local_peer(ip: str) -> bool:
    return ip in LOCAL_PEERS


def phone_url(port: int) -> str | None:
    ips = telefon.lan_addresses()
    return f"http://{ips[0]}:{port}/" if ips else None


def make_server(service: EditService, log_path, port: int = 0,
                phone: PhoneAccess | None = None) -> tuple[ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        server_version = "TankHaritasi"

        def log_message(self, *a):  # konsola hücre içeriği sızmasın
            pass

        # -- yardımcılar
        def _hosts(self):
            p = self.server.server_address[1]
            hosts = {f"127.0.0.1:{p}", f"localhost:{p}"}
            if phone is not None:
                hosts |= {f"{ip}:{p}" for ip in telefon.lan_addresses()}
            return hosts

        def _local(self) -> bool:
            return is_local_peer(self.client_address[0])

        def _device_ok(self) -> bool:
            if self._local():
                return True
            if phone is None:
                return False
            try:
                c = SimpleCookie(self.headers.get("Cookie") or "")
            except CookieError:
                return False
            return phone.check(c[COOKIE].value if COOKIE in c else None)

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=()):
            self.send_response(code)
            for k, v in extra:
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200, extra=()):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra=extra)

        def _cookie(self, device_token: str):
            return ("Set-Cookie", f"{COOKIE}={device_token}; Max-Age={COOKIE_MAX_AGE}; Path=/; HttpOnly; SameSite=Lax")

        def _pair_page(self, note=""):
            self._send(200, PAIR_PAGE.replace("__NOTE__", note).encode("utf-8"), "text/html; charset=utf-8")

        def _page(self):
            info = {"remote": not self._local(), "enabled": phone is not None}
            body = PAGE.replace("__TOKEN__", token).replace("__PHONE__", json.dumps(info))
            self._send(200, body.encode("utf-8"), "text/html; charset=utf-8")

        def _guard(self, api: bool) -> bool:
            if self.headers.get("Host") not in self._hosts():
                self._json({"ok": False, "message": "Geçersiz Host"}, 403); return False
            origin = self.headers.get("Origin")
            if origin and origin not in {f"http://{h}" for h in self._hosts()}:
                self._json({"ok": False, "message": "Geçersiz Origin"}, 403); return False
            if api and not self._device_ok():
                self._json({"ok": False, "message": "Bu cihaz eşleşmemiş"}, 403); return False
            if api and not secrets.compare_digest(self.headers.get("X-Session-Token", ""), token):
                self._json({"ok": False, "message": "Oturum anahtarı geçersiz"}, 403); return False
            return True

        # -- yönlendirme
        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                if self._guard(False):
                    self._page() if self._device_ok() else self._pair_page()
                return
            if url.path in PUBLIC_ASSETS:          # simge/manifest: hasta verisi içermez
                if self._guard(False):
                    body = MANIFEST.encode("utf-8") if url.path.endswith("webmanifest") else \
                        telefon.icon_png(int(url.path[6:-4]))
                    self._send(200, body, PUBLIC_ASSETS[url.path])
                return
            if url.path == "/eslestir" and phone is not None:      # QR bağlantısı
                if self._guard(False):
                    key = parse_qs(url.query).get("k", [""])[0]
                    dev = phone.pair(key=key, user_agent=self.headers.get("User-Agent", ""))
                    if dev:
                        self.send_response(303)
                        self.send_header(*self._cookie(dev))
                        self.send_header("Location", "/")
                        self.send_header("Content-Length", "0")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                    else:
                        self._pair_page("Bu QR kodun süresi dolmuş ya da kullanılmış. Bilgisayardan yeni kod alın.")
                return
            if not url.path.startswith("/api/") or not self._guard(True):
                if not url.path.startswith("/api/"):
                    self._json({"ok": False, "message": "yok"}, 404)
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/api/state":
                    self._json(service.state())
                elif url.path == "/api/sheet":
                    self._json(service.sheet_view(q["name"], int(q.get("row0", 1)), int(q.get("rows", 50)),
                                                  q.get("fresh") == "1"))
                elif url.path == "/api/search":
                    self._json({"hits": service.search(q.get("q", ""))})
                elif url.path == "/api/map":
                    self._json(service.map_view(int(q["tank"])))
                elif url.path == "/api/reg/options":
                    self._json(service.reg_options())
                elif url.path == "/api/log":
                    self._json({"lines": service.recent_log(log_path)})
                elif url.path == "/api/telefon":
                    if not self._local():
                        self._json({"ok": False, "message": "Yalnızca bilgisayardan"}, 403); return
                    p = self.server.server_address[1]
                    self._json({"ok": True, "enabled": phone is not None,
                                "url": phone_url(p) if phone else None,
                                "devices": phone.list_devices() if phone else []})
                else:
                    self._json({"ok": False, "message": "yok"}, 404)
            except Exception as e:  # noqa: BLE001
                self._json({"ok": False, "message": str(e)}, 400)

        def do_POST(self):
            url = urlparse(self.path)
            if url.path == "/api/eslestir" and phone is not None:   # 6 haneli kodla eşleştirme (anahtarsız)
                self._pair_with_code(); return
            if not self._guard(True):
                return
            if not self._local() and (url.path == "/api/shutdown" or url.path.startswith("/api/telefon")):
                self._json({"ok": False, "message": "Bu işlem yalnızca bilgisayardan yapılabilir"}, 403); return
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._json({"ok": False, "message": "JSON bekleniyor"}, 415); return
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._json({"ok": False, "message": "çok büyük"}, 413); return
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if url.path == "/api/propose":
                    self._json(service.propose(body["sheet"], body["cell"], body.get("value", "")))
                elif url.path == "/api/apply":
                    self._json(service.apply(body["id"]))
                elif url.path == "/api/reg/suggest":
                    self._json(service.reg_suggest(dict(body)))
                elif url.path == "/api/reg/preview":
                    self._json(service.reg_preview(str(body["plan_id"]), list(body["items"])))
                elif url.path == "/api/reg/apply":
                    self._json(service.reg_apply(str(body["id"])))
                elif url.path == "/api/telefon/yeni":
                    if phone is None:
                        self._json({"ok": False, "message": "Telefon erişimi kapalı"}); return
                    base = phone_url(self.server.server_address[1])
                    if not base:
                        self._json({"ok": False, "message": "Bu bilgisayar bir Wi-Fi/yerel ağa bağlı görünmüyor."}); return
                    pr = phone.new_pairing()
                    link = f"{base}eslestir?k={pr['key']}"
                    self._json({"ok": True, "code": pr["code"], "url": base, "expires_in": pr["expires_in"],
                                "qr": telefon.qr_svg_data_uri(link)})
                elif url.path == "/api/telefon/kaldir":
                    n = phone.revoke_all() if phone else 0
                    self._json({"ok": True, "removed": n})
                elif url.path == "/api/shutdown":
                    self._json({"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                elif url.path == "/api/map/slot":
                    self._json(service.map_slot(str(body["id"])))
                elif url.path == "/api/map/find":
                    self._json(service.map_find(str(body.get("q", "")), body.get("tank"), body.get("date")))
                elif url.path == "/api/rem/search":
                    self._json(service.rem_search(str(body.get("q", "")), body.get("date")))
                elif url.path == "/api/rem/preview":
                    self._json(service.rem_preview(list(body["items"])))
                elif url.path == "/api/rem/apply":
                    self._json(service.rem_apply(str(body["id"])))
                elif url.path == "/api/decline":
                    self._json(service.decline(body["id"]))
                elif url.path == "/api/commit/prepare":
                    self._json(service.prepare_commit())
                elif url.path == "/api/commit":
                    self._json(service.commit())
                else:
                    self._json({"ok": False, "message": "yok"}, 404)
            except Exception as e:  # noqa: BLE001
                self._json({"ok": False, "message": str(e)}, 400)

        def _pair_with_code(self):
            if self.headers.get("Host") not in self._hosts():
                self._json({"ok": False, "message": "Geçersiz Host"}, 403); return
            origin = self.headers.get("Origin")
            if origin and origin not in {f"http://{h}" for h in self._hosts()}:
                self._json({"ok": False, "message": "Geçersiz Origin"}, 403); return
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._json({"ok": False, "message": "JSON bekleniyor"}, 415); return
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1024:
                self._json({"ok": False, "message": "çok büyük"}, 413); return
            try:
                code = str(json.loads(self.rfile.read(n) or b"{}").get("code", ""))
            except (ValueError, AttributeError):
                self._json({"ok": False, "message": "geçersiz istek"}, 400); return
            dev = phone.pair(code=code, user_agent=self.headers.get("User-Agent", ""))
            if dev:
                self._json({"ok": True}, extra=[self._cookie(dev)])
            else:
                self._json({"ok": False, "message": "Kod yanlış ya da süresi dolmuş. Bilgisayardan yeni kod alın."})

    bind = "0.0.0.0" if phone is not None else "127.0.0.1"
    try:
        srv = ThreadingHTTPServer((bind, port), Handler)
    except OSError:                       # tercih edilen port doluysa (ör. program zaten açık) boş bir port seç
        if not port:
            raise
        srv = ThreadingHTTPServer((bind, 0), Handler)
    return srv, token


def serve_in_thread(srv) -> threading.Thread:
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return t
