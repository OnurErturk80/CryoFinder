// Çevrimdışı çalışma: uygulama dosyaları önbellekte tutulur. Hasta verisi/Excel dosyası asla önbelleğe alınmaz
// (dosya yalnızca seçildiği anda cihazın belleğinde işlenir).
const CACHE = 'tank-haritasi-c6685e053b7a';
const FILES = ["./", "index.html", "manifest.webmanifest", "vendor/xlsx.full.min.js", "vendor/jszip.min.js", "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png", "vendor/fonts/barlow-latin-400-normal.woff2", "vendor/fonts/barlow-latin-500-normal.woff2", "vendor/fonts/barlow-latin-600-normal.woff2", "vendor/fonts/barlow-latin-ext-400-normal.woff2", "vendor/fonts/barlow-latin-ext-500-normal.woff2", "vendor/fonts/barlow-latin-ext-600-normal.woff2", "vendor/fonts/barlow-semi-condensed-latin-600-normal.woff2", "vendor/fonts/barlow-semi-condensed-latin-700-normal.woff2", "vendor/fonts/barlow-semi-condensed-latin-ext-600-normal.woff2", "vendor/fonts/barlow-semi-condensed-latin-ext-700-normal.woff2"];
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
