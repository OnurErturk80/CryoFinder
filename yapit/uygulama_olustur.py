"""Telefona kurulan, kendi başına çalışan uygulamayı (docs/) yapıt kaynağından üretir.

Kaynak tek: yapit/tank_haritasi.html (Claude yapıtı olarak da kullanılır). Bu betik ondan docs/index.html üretir:
- CDN kütüphaneleri yerine docs/vendor/ içindeki kopyalar (internet gerekmez),
- ana ekran simgesi, tam ekran (standalone) ayarları,
- çevrimdışı çalışma için service worker (sw.js; sürüm adı içerik özetinden).

Çalıştırma:  python yapit/uygulama_olustur.py
docs/ klasörü GitHub Pages ile yayınlanır; telefonda "Ana Ekrana Ekle" ile kurulur.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "yapit" / "tank_haritasi.html"
OUT = ROOT / "docs"
sys.path.insert(0, str(ROOT))

from tank_haritasi.telefon import icon_png  # noqa: E402  (bağımlılıksız PNG simge üretici)

CDN = {
    '<script src="https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js"></script>':
        '<script src="vendor/xlsx.full.min.js"></script>',
    '<script src="https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js"></script>':
        '<script src="vendor/jszip.min.js"></script>',
}

HEAD = """<link rel="manifest" href="manifest.webmanifest">
<link rel="apple-touch-icon" href="icons/icon-180.png">
<link rel="icon" type="image/png" href="icons/icon-192.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Tank haritası">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#0d1b2a">
"""

SW_REGISTER = """<script>
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', function () { navigator.serviceWorker.register('sw.js').catch(function () {}); });
}
</script>
"""

MANIFEST = {
    "name": "Tank haritası", "short_name": "Tank haritası", "lang": "tr",
    "start_url": "./", "scope": "./", "display": "standalone",
    "background_color": "#eef3f7", "theme_color": "#0d1b2a",
    "icons": [{"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
}

SW = """// Çevrimdışı çalışma: uygulama dosyaları önbellekte tutulur. Hasta verisi/Excel dosyası asla önbelleğe alınmaz
// (dosya yalnızca seçildiği anda cihazın belleğinde işlenir).
const CACHE = 'tank-haritasi-__VERSION__';
const FILES = __FILES__;
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== location.origin) return;
  // Sayfanın kendisi: önce ağ (güncelleme gelsin), ağ yoksa önbellek. Diğer dosyalar: önce önbellek.
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put('./', c)); return r; })
      .catch(() => caches.match('./')));
    return;
  }
  e.respondWith(caches.match(req, { ignoreSearch: true }).then(r => r || fetch(req)));
});
"""


def build() -> None:
    html = SRC.read_text(encoding="utf-8")
    for old, new in CDN.items():
        if old not in html:
            raise SystemExit(f"Kaynakta beklenen kütüphane satırı yok: {old}")
        html = html.replace(old, new)
    html = html.replace("</title>", "</title>\n" + HEAD, 1)
    html = html.replace("</body>", SW_REGISTER + "</body>", 1)

    (OUT / "icons").mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        (OUT / "icons" / f"icon-{size}.png").write_bytes(icon_png(size))
    (OUT / "manifest.webmanifest").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")

    files = ["./", "index.html", "manifest.webmanifest", "vendor/xlsx.full.min.js", "vendor/jszip.min.js",
             "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png"]
    h = hashlib.sha256()
    for f in files[1:]:
        h.update((OUT / f).read_bytes())
    sw = SW.replace("__VERSION__", h.hexdigest()[:12]).replace("__FILES__", json.dumps(files))
    (OUT / "sw.js").write_text(sw, encoding="utf-8")
    print(f"docs/ güncellendi (sürüm {h.hexdigest()[:12]}).")


if __name__ == "__main__":
    build()
