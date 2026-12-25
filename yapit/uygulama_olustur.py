"""Telefona kurulan, kendi başına çalışan uygulamayı (docs/) yapıt kaynağından üretir.

Kaynak tek: yapit/tank_haritasi.html (Claude yapıtı olarak da kullanılır). Bu betik ondan docs/index.html üretir:
- CDN kütüphaneleri yerine docs/vendor/ içindeki kopyalar (internet gerekmez),
- ana ekran simgesi, tam ekran (standalone) ayarları,
- çevrimdışı çalışma için service worker (sw.js; sürüm adı içerik özetinden).

Çalıştırma:  python yapit/uygulama_olustur.py            (docs/ güncellenir)
             python yapit/uygulama_olustur.py --paket    (+ dist/Tank-Haritasi-bilgisayar.zip)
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

import zipfile  # noqa: E402

sys.path.insert(0, str(ROOT / "yapit"))
import simge  # noqa: E402  (bağımlılıksız PNG/ICO/ICNS simge üretici)

PC = ROOT / "yapit" / "pc"
DIST = ROOT / "dist"
PACK = "Tank Haritası"
README = """Tank Haritası — bilgisayar sürümü
==================================
İnternet, Claude ya da GitHub hesabı gerekmez. Excel dosyası yalnızca bu bilgisayarda işlenir.

Önce bu klasörü kalıcı bir yere koyun (ör. Belgeler). Sonra:

WINDOWS
  "Windows kurulum.cmd" dosyasına çift tıklayın. Masaüstüne ve Başlat menüsüne kendi simgesiyle
  "Tank Haritası" eklenir ve uygulama açılır. Sonraki açılışlarda masaüstündeki simgeyi kullanın.
  (Windows "bilinmeyen yayıncı" derse: Ek bilgi → Yine de çalıştır.)

MAC
  "Tank Haritası.app" simgesini Dock'a sürükleyebilirsiniz. İlk açılışta macOS uyarı verirse:
  simgeye sağ tıklayın → Aç → Aç. (Sistem Ayarları → Gizlilik ve Güvenlik → "Yine de aç" da olur.)

Uygulama Chrome/Edge varsa adres çubuğu olmayan kendi penceresinde, yoksa varsayılan tarayıcıda açılır.
Kurulum istemezseniz "uygulama/index.html" dosyasına çift tıklamanız da yeterli.

KAYDETME
  "Dosyayı kaydet" düğmesi Chrome/Edge'de "Farklı kaydet" penceresini açar; OneDrive klasörünü
  doğrudan seçebilirsiniz. Diğer tarayıcılarda dosya İndirilenler klasörüne iner.
"""

CDN = {
    '<script src="https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js"></script>':
        '<script src="vendor/xlsx.full.min.js"></script>',
    '<script src="https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js"></script>':
        '<script src="vendor/jszip.min.js"></script>',
}

FONT_BASES = ["https://cdn.jsdelivr.net/npm/@fontsource/barlow@5.3.1/files/",
              "https://cdn.jsdelivr.net/npm/@fontsource/barlow-semi-condensed@5.3.1/files/"]

HEAD = """<link rel="manifest" href="manifest.webmanifest">
<link rel="apple-touch-icon" href="icons/icon-180.png">
<link rel="icon" type="image/png" href="icons/icon-192.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Tank haritası">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#0f3b52">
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
    "background_color": "#0f3b52", "theme_color": "#0f3b52",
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
    for base in FONT_BASES:
        if base not in html:
            raise SystemExit(f"Kaynakta beklenen yazı tipi adresi yok: {base}")
        html = html.replace(base, "vendor/fonts/")
    html = html.replace("</title>", "</title>\n" + HEAD, 1)
    html = html.replace("</body>", SW_REGISTER + "</body>", 1)

    (OUT / "icons").mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):                    # telefon simgeleri tam kare (iOS köşeleri kendisi yuvarlar)
        (OUT / "icons" / f"icon-{size}.png").write_bytes(simge.render(size))
    (OUT / "manifest.webmanifest").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")

    files = ["./", "index.html", "manifest.webmanifest", "vendor/xlsx.full.min.js", "vendor/jszip.min.js",
             "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png"]
    files += sorted("vendor/fonts/" + f.name for f in (OUT / "vendor" / "fonts").glob("*.woff2"))
    h = hashlib.sha256()
    for f in files[1:]:
        h.update((OUT / f).read_bytes())
    sw = SW.replace("__VERSION__", h.hexdigest()[:12]).replace("__FILES__", json.dumps(files))
    (OUT / "sw.js").write_text(sw, encoding="utf-8")
    print(f"docs/ güncellendi (sürüm {h.hexdigest()[:12]}).")


def package_pc() -> Path:
    """dist/Tank-Haritasi-bilgisayar.zip: uygulama klasörü + Mac .app + Windows kurulum + BENİ OKU."""
    DIST.mkdir(exist_ok=True)
    out = DIST / "Tank-Haritasi-bilgisayar.zip"
    win = {s: simge.render(s, rounded=True) for s in (16, 24, 32, 48, 256)}
    mac = {s: simge.render(s, rounded=True) for s in (128, 256, 512)}

    def add(z, arc, data, exe=False):
        info = zipfile.ZipInfo(f"{PACK}/{arc}", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = ((0o100755 if exe else 0o100644) << 16)
        info.create_system = 3                       # unix: izinler korunur (Mac'te .app çalışsın)
        z.writestr(info, data)

    with zipfile.ZipFile(out, "w") as z:
        for f in sorted(OUT.rglob("*")):
            rel = f.relative_to(OUT).as_posix()
            if f.is_file() and rel not in ("AZURE_KAYIT.md", ".nojekyll"):
                add(z, "uygulama/" + rel, f.read_bytes())
        add(z, "uygulama/windows/kurulum.ps1", (PC / "windows" / "kurulum.ps1").read_bytes())
        add(z, "uygulama/windows/tank-haritasi.ico", simge.ico(win))
        add(z, "Windows kurulum.cmd", (PC / "Windows kurulum.cmd").read_bytes())
        app = PC / "Tank Haritası.app" / "Contents"
        add(z, "Tank Haritası.app/Contents/Info.plist", (app / "Info.plist").read_bytes())
        add(z, "Tank Haritası.app/Contents/MacOS/TankHaritasi", (app / "MacOS" / "TankHaritasi").read_bytes(), exe=True)
        add(z, "Tank Haritası.app/Contents/Resources/AppIcon.icns", simge.icns(mac))
        add(z, "BENİ OKU.txt", README.replace("\n", "\r\n").encode("utf-8-sig"))
    print(f"{out.relative_to(ROOT)} hazır.")
    return out


if __name__ == "__main__":
    build()
    if "--paket" in sys.argv:
        package_pc()
