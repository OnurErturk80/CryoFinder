# CryoFinder — OneDrive tank haritası düzenleyici

OneDrive'daki (kişisel Microsoft hesabı) `.xlsx` tank haritasını, **diske kaydetmeden**, güvenli biçimde düzenler.

## Güvenlik kuralları (kodda zorunlu)
- **Silme yok:** HTTP istemcisi yalnızca GET/POST/PUT/PATCH bilir; `DELETE` istisna fırlatır (test: `test_no_delete_anywhere`).
- **Yedek:** ilk onaylı değişiklikten önce `Yedekler/<ad>_yedek_<YYYY-MM-DD_HHMMSS>.xlsx` oluşturulur
  (aynı adlı dosyanın üzerine asla yazılmaz). Yedek alınamazsa hiçbir şey yazılmaz.
- **Onay:** her hücre değişikliği için ayrı `[e/H]` sorusu; onay atlama bayrağı yoktur, terminal gerekir.
- **Kayıt:** `degisiklik_kaydi.jsonl` (eklemeli; onaylanan/reddedilen/başarısız her olay, eski→yeni değer, eTag, yedek yolu).
- **Gerçek dosya:** `--production` + dosya adını yazma gerekir; adında `TEST` olmayan dosyaya `--production`'sız yazılmaz.
- **Gizlilik:** `.env` (Client ID), `.token_cache.json`, değişiklik kaydı ve `*.xlsx` `.gitignore`'dadır.
- Formül içeren hücrelerin üzerine ve `=` ile başlayan değerler yazılmaz.

## Kurulum
`pip install -r requirements.txt`, [docs/AZURE_KAYIT.md](docs/AZURE_KAYIT.md) adımlarını izleyin, `.env.example` → `.env`.

## Kolay başlatma (terminal yazmadan)
- **Mac:** klasördeki **`Tank Haritasi.command`** dosyasına çift tıklayın (Dock'a sürükleyebilirsiniz). İlk açılışta sanal
  ortamı ve paketleri kendisi kurar; `.env` yoksa/boşsa Client ID için açar. Sonra Microsoft girişi ve arayüz tarayıcıda açılır.
  macOS "tanımlanamayan geliştirici" derse: dosyaya sağ tık → Aç.
- **Windows:** **`Tank Haritasi.bat`** dosyasına çift tıklayın (aynı adımlar).
- Kapatmak için arayüzde sağ üstteki **Kapat**, ya da terminal penceresinde `Ctrl+C` / pencereyi kapatma.
- Normal başlatmada arayüz yalnızca bu bilgisayardan erişilir (127.0.0.1). Telefondan kullanmak için aşağıya bakın.

## Telefondan kullanma (aynı Wi-Fi)
1. Bilgisayarda **`Tank Haritasi Telefon.command`** (Mac) / **`Tank Haritasi Telefon.bat`** (Windows) ile açın
   (ya da `python -m tank_haritasi gui --telefon`). Bilgisayar "gelen bağlantılara izin verilsin mi?" diye sorarsa
   **İzin ver** deyin (Windows'ta yalnızca *Özel ağlar*).
2. Bilgisayardaki arayüzde sağ üstteki **Telefon** düğmesine basın: QR kod ve 6 haneli kod çıkar (5 dakika geçerli, tek kullanımlık).
3. Telefon kamerasıyla QR'ı okutun ya da telefonda gösterilen adresi açıp kodu yazın. Telefon artık bağlıdır.
4. Simge için: iPhone'da Safari → Paylaş → **Ana Ekrana Ekle**; Android'de Chrome → ⋮ → **Ana ekrana ekle**.
   iPhone'da simgeden ilk açılışta kod bir kez daha istenebilir (iOS ana ekran uygulamasının çerezleri ayrıdır).
- Telefon, program bilgisayarda **telefon modunda açıkken** çalışır; bilgisayar kapalıysa ya da başka ağdaysanız açılmaz.
  Bilgisayarın yerel adresi değişirse (modem yeniden başlayınca olabilir) telefondan yeniden eşleştirin.
- Güvenlik: eşleşmemiş cihazlar hiçbir veri ya da oturum anahtarı alamaz; eşleşen telefona HttpOnly bir cihaz anahtarı
  verilir, diskte (`.telefon_cihazlari.json`, git dışında) yalnızca SHA-256 özeti tutulur. 5 yanlış kodda kod iptal olur.
  Telefondan programı kapatmak ve telefon eklemek/kaldırmak mümkün değildir; **Telefon → Tüm telefonları kaldır** ile
  bütün telefonların erişimi bilgisayardan kesilir. Bağlantı HTTP'dir (şifrelenmez): yalnızca güvendiğiniz, parolalı
  Wi-Fi'de kullanın; misafir/açık ağlarda kullanmayın.

## Kendi başına çalışan uygulama (telefon ve bilgisayar; hesap gerekmez)
`docs/` klasörü, "Tank haritası · yer önerisi" aracının kurulabilir sürümüdür: Excel dosyası seçilir, harita/arama/yer önerisi
cihazda çalışır, değişiklikler yeni bir kopyaya yazılır. Kütüphaneler içindedir (`docs/vendor/`), internet, Claude ya da
GitHub hesabı gerekmez; Excel dosyası hiçbir yere gönderilmez ve önbelleğe alınmaz.
- **Bilgisayar, kurulumsuz:** `docs/index.html` dosyasına çift tıklayın (Chrome, Edge veya Safari). Kaydederken
  Chrome/Edge "Farklı kaydet" penceresi açar; OneDrive klasörünü doğrudan seçebilirsiniz.
- **Telefon (ve istenirse bilgisayar) için tek seferlik yayın:** GitHub'da **Settings → Pages** → *Deploy from a branch* →
  bu dal ve **/docs** klasörü → Save. Adres: `https://onurerturk80.github.io/CryoFinder/`.
  - iPhone: Safari'de açın → Paylaş → **Ana Ekrana Ekle**. Kendi simgesiyle, çubuksuz tam ekran açılır; ilk açılıştan
    sonra internetsiz de çalışır. Kaydet → paylaşım menüsünden **Dosyalar'a Kaydet** veya **OneDrive**.
  - Android: Chrome → ⋮ → **Uygulamayı yükle / Ana ekrana ekle**.
  - Bilgisayar: Chrome/Edge adres çubuğundaki **Yükle** simgesi; Mac Safari'de Dosya → **Dock'a Ekle**.
- Kaynak tektir: `yapit/tank_haritasi.html` (Claude yapıtı da bundan). Değiştirdikten sonra `python yapit/uygulama_olustur.py`
  çalıştırın; test, `docs/`'un güncel olmadığını yakalar.

## Kullanım (varsayılan hedef: TANK_HARITASI_TEST.xlsx)
```
python -m tank_haritasi login                # tarayıcı olmayan ortamda: --device-code
python -m tank_haritasi probe                 # Excel API çalışıyor mu? (salt-okunur)
python -m tank_haritasi probe --write-probe   # + yedekli, onaylı, içeriği değiştirmeyen yazma testi
python -m tank_haritasi sheets
python -m tank_haritasi show Sayfa1 --range A1:L30
python -m tank_haritasi find "Hasta"
python -m tank_haritasi set -c "Sayfa1!B3=Yeni değer" -c "Sayfa1!B4="
```
`--mode auto` (varsayılan): Excel API çalışıyorsa onu, çalışmıyorsa dosyayı yalnızca bellekte açıp
`If-Match: <eTag>` ile geri yükleyen yöntemi seçer. `--mode excel-api|memory` ile zorlanabilir.

## Tarayıcı arayüzü (önerilen)
```
python3 -m tank_haritasi gui
```
Yalnızca bu bilgisayardan erişilen (127.0.0.1) yerel bir sayfa açar: sayfa seç, ara, hücreye tıkla, yeni değeri yaz,
eski→yeni farkını gör, **Onayla ve uygula**'ya bas. Kurallar CLI ile aynıdır: onaydan önce hiçbir şey yazılmaz, ilk onayda
`Yedekler/`'e yedek alınır, her olay `degisiklik_kaydi.jsonl`'e yazılır, silme yok. Siz incelerken hücre başkasınca
değiştirilirse uygulama reddedilir. Gerçek dosya için `--production` (başlangıçta terminalde dosya adı sorulur).
Güvenlik: oturum anahtarı, Host/Origin denetimi, yalnızca JSON POST; diğer web siteleri arayüzü kullanamaz.
Hücreler Excel'de göründüğü biçimde (tarihler dahil) gösterilir.

## Yeni hasta kaydı (arayüzde "Yeni hasta" sekmesi)
Mevcut kullanılan araçtaki ("Tank haritası · yer önerisi") kuralların aynısı:
- Hasta bilgileri (soyad, ad, eşi, tarih), örnek türü (**embriyo/oosit** ya da **sperm**), hangi tanklar, straw'lar tek tek
  (Cryolock / Vitrifit / Cryotop / Rapid-i + HÜCRE; HÜCRE boş bırakılabilir). Sperm için hücre, vial sayısı, not.
- **En fazla 3 öneri**, her biri gerekçeli ve goblet şeridiyle: aynı hastanın straw'ları aynı bölümde (+50), aynı gobletin
  diğer katında (+20), aynı canister'da (+8); yarı dolu bölüm önce doldurulur (yeni bölüm açılmaz), tam dolduran seçenek +10;
  birden fazla bölüme bölünen plan her ek bölüm için −60.
- **Renk gobletteki sıraya göre:** 1. sıra MAVİ, 2. SARI, 3. TURUNCU, 4. YEŞİL; kullanılmışsa sıradaki boş renk. Aynı bölümde renk
  tekrarlanmaz (bu araç tekrara hiç izin vermez). Renk önerilen değerle gelir, onay adımında değiştirilebilir.
- **VİAL biçimi:** `1 CRYOLOCKSARI 2`, `1 VİTRİFİTMAVİ 1`; rapidi `1 RAPIDI 3` (sondaki sayı gobletteki sıra).
  Rapidi renksizdir ve rapidi ile renkli straw aynı bölümde karışmaz. Sperm: harf satırında tüm vial'ler tek satıra (`3 (100 MİLYON)`).
- **Okunan düzenler:** Tank 1 / 2 / 5 (alt ve üst kat), **Tank 4** (harf + Ü/A), **Yeni sperm**, **Sayfa1 (eski sperm)** ve
  **küçük tank** (HARF bloğu). Dolu sayılma: soyad, ad, eşi, tarih, HÜCRE ya da VİAL'den biri doluysa.
- Tüm hücre değişiklikleri önizlenir ve tek **Onayla** ile (önce yedek) yazılır. Yazmadan hemen önce hedef hücrelerin
  boş olduğu yeniden denetlenir. Tarih Excel'de gerçek tarih olarak, komşu tarih hücresinin biçimiyle yazılır.
- Hasta aramada (Tank haritası ve Hasta çıkar): tüm kelimeler soyad+ad+eşi içinde geçmeli; isteğe bağlı tarih.
`yerler --straw N --tur CRYOLOCK` komut satırında aynı planlayıcıyı çalıştırır.

## Hasta çıkarma (arayüzde "Hasta çıkar" sekmesi)
Soyad/ad ile arama → temizlenecek straw satırlarını işaretleme → önizleme (eski değerler, yeni = boş) → onay. Yalnızca
SOYAD, AD, EŞİ, TARİH, HÜCRE ve VİAL hücrelerinin **içeriği** boşaltılır; dosya, satır ve NO etiketi silinmez (programda
silme isteği/HTTP DELETE yoktur). Önce yedek alınır; eski değerler değişiklik kaydında tutulur. Onay sırasında satır
başkasınca değiştirilmişse hiçbir şey silinmez. Boşalan renk, o goblet için yeniden seçilebilir olur.
Harita sekmesinde "Tümü" seçeneğiyle sayfanın tamamı tek seferde listelenir.

## Görsel tank haritası (arayüzde "Tank haritası" sekmesi)
Seçilen tank için her canister bir sütun; her goblet bir satır; üst ve alt kat 4'er nokta: boş = kesik çizgili daire,
mavi/sarı/yeşil/turuncu = renkli straw (içinde harf: M, S, Y, T), R = rapidi (renksiz), ? = dolu ama renk okunamadı.
Üstte tankın boş/dolu özeti. Hasta adlarını haritanın verisi içermez: bir noktaya tıklayınca ya da hasta ararken (soyad/ad)
o hastanın straw'ları kırmızı halkayla işaretlenir. Standart olmayan kayıtlar (tek satırlık gobletler, ek straw satırları, NO etiketi olmayan dolu satırlar) da haritada
gösterilir (sarı zeminli goblet / "Etiketsiz kayıtlar" bloğu), aranabilir ve çıkarılabilir; yer önerisinde ise kullanılmaz.

## Bellek-içi yöntemin sınırları
Yükleme öncesi doğrulanır: yalnızca onaylı hücreler değişti mi; grafik/resim/pivot gibi parçalar kaybolacak mı
(kaybolacaksa yüklenmez). Formüllerin önbellek değerleri Excel açıldığında yeniden hesaplanır.
Başka biri dosyayı okuduktan sonra değiştirirse (412) hiçbir şey yazılmaz.
