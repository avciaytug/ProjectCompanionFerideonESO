# Feride Yoldaş — Elder Scrolls Online için Türkçe yapay zekâ yol arkadaşı

[![testler](https://github.com/avciaytug/ProjectCompanionFerideonESO/actions/workflows/test.yml/badge.svg)](https://github.com/avciaytug/ProjectCompanionFerideonESO/actions/workflows/test.yml) [![Lisans: MIT](https://img.shields.io/badge/lisans-MIT-blue.svg)](LICENSE)

Feride, The Elder Scrolls Online'da (ESO) yanında yürüyen, Türkçe konuşan bir yol arkadaşıdır:

- Aktif görevini, adımlarını, hedeflerini, bulunduğun bölgeyi ve NPC konuşmalarını oyundan **canlı** bilir.
- NPC konuşmalarını ve seçenekleri oyunun üstünde **Türkçe altyazı** olarak gösterir.
- Oyun içi panelden ya da ayrı penceresinden onunla **Türkçe sohbet** edersin.
- Yıllardır açık kalmış bir görevde **"nerede kalmıştım?"** diye sorabilirsin. Feride görev günlüğünü ve yerel **UESP bilgi tabanını** eşleştirip hikâyeyi hatırlatır, şu anki adımı ve sıradakini söyler.
- Tamamen **yerel** çalışır: model kendi bilgisayarındaki llama.cpp sunucusudur; oyun belleğine dokunulmaz, oyuna girdi gönderilmez.

## Sıfırdan kurulum (tek komut)

PowerShell'de çalıştırın (yönetici izni gerekmez; her adım onay sorar):

```powershell
irm https://raw.githubusercontent.com/avciaytug/ProjectCompanionFerideonESO/main/kur.ps1 | iex
```

Betik sırasıyla şunları yapar:

1. Feride dosyalarını `%LOCALAPPDATA%\FerideYoldas` klasörüne indirir. Güncellemede `veri\` klasörü korunur.
2. Python 3.12'yi bulur; yoksa `winget` ile yalnızca bu kullanıcı için kurar.
3. ESO klasörünü bulur ve eklentiyi `AddOns\FerideYoldas` altına kurar.
4. Yerel modeli hazırlar:
   - `127.0.0.1:8080` üzerinde çalışan bir llama-server ya da FerIDE modelleri varsa onları kullanır.
   - Yoksa llama.cpp (Vulkan) ile Gemma 4 12B Q4_K_M'yi (~7 GB) indirir ve SHA-256 ile doğrular.
5. UESP wiki'sinin resmi dökümünden yerel ESO bilgi tabanını kurar (~190 MB, ~4 dk).
6. Masaüstüne ve Başlat menüsüne "Feride Yoldaş" kısayolu ekler. Feride'yi Windows açılışında arka planda başlayacak şekilde ayarlar; oyun açılınca çeviriler kendiliğinden hazır olur. Sonra Feride'yi başlatır.

Gözetimsiz kurulum için ortam değişkenleri:

| Değişken | Etkisi |
|---|---|
| `FERIDE_YOLDAS_EVET=1` | Tüm sorulara "evet" der. |
| `FERIDE_YOLDAS_ATLA=model,bilgi` | Belirtilen adımları atlar. |
| `FERIDE_YOLDAS_HEDEF=<klasör>` | Kurulum klasörünü değiştirir. |
| `FERIDE_YOLDAS_MODEL=<gguf>` | İndirilecek GGUF dosyasını seçer (ör. Q8_0). |

Depoyu klonladıysanız `kur.bat` aynı kurulumu yerel kopyadan, indirmeden yapar.

## Nasıl çalışır (mimari)

ESO eklentileri Lua sandbox'ında çalışır: HTTP, soket ya da dosya yazma yoktur. SavedVariables da yalnızca `/reloadui` sırasında ya da çıkışta yazılır. Bu yüzden şu kanallar kullanılır:

| Yön | Kanal | Ne zaman |
|---|---|---|
| Oyun → Feride | **Veri şeridi**: eklenti sol üst köşeye 96×12 hücrelik küçük bir siyah/beyaz şerit çizer (3 px hücre, Adler-32 sağlama, kalibrasyon). Masaüstü uygulaması bu bölgeyi ekrandan okur; şerit yalnızca veri giderken görünür. | Canlı (~1 sn) |
| Oyun → Feride | **SavedVariables**: tam anlık görüntü. | `/reloadui`, çıkış |
| Feride → Ekran | **Oyun üstü katmanlar**: Türkçe altyazı ve oyun içi panelin metin alanının üstünde canlı sohbet. Tıklamaları geçiren, odak çalmayan ayrı pencerelerdir (Discord katmanı gibi). | Canlı |
| Feride → Oyun | **`FerideYoldas_Veri.lua`**: çeviriler ve Feride ipuçları eklenti klasörüne yazılır. | `/reloadui` sonrası |

Notlar:
- Ekran okuma OBS'nin pencere yakalamasıyla aynı yöntemdir: şerit görünürken ekrandan okunur, başka bir pencerenin altında kalırsa `PrintWindow` kullanılır.
- HDR açıkken arayüz grileri parlatılır (ölçüm: 85 → 223, 170 ve 255 → 255). Bu yüzden şerit varsayılan olarak yalnızca siyah/beyaz (kip 1) kodlanır.

Klasörler:
- `addon/FerideYoldas/`: oyun eklentisi (yalnızca Lua ve `Bindings.xml`).
- `feride_yoldas/`: masaüstü uygulaması (yalnızca Python standart kütüphanesi). İçinde ekran yakalama ve çözücü, oyun durumu, çeviri kuyruğu, sohbet, model yöneticisi, UESP bilgi tabanı, oyun üstü katmanlar ve yerel arayüz (`web/`, 127.0.0.1) var.
- `tests/`: oyun gerektirmeyen testler.
- `veri/` (depoda yok): ayarlar, çeviri önbelleği, hikâye günlüğü, bilgi tabanı, indirilen modeller.

## Kullanım

**Otomatik hazırlık (önerilen):** Feride Windows açılışında penceresiz başlar ve oyunu bekler. Kurulum betiği bunu sorar; sonradan Ayarlar → Otomatik hazırlık ya da `python -m feride_yoldas baslangic ac|kapat` ile değiştirilebilir.

- ESO açılınca köprü bağlanır.
- Çeviri modeli kapalıysa Ayarlar'da seçilen model (ör. Gemma 4 12B) çeviri profilinin portunda kendiliğinden başlatılır. Oyun ekranında "Feride hazır" bildirimi çıkar; ilk NPC konuşmasında Türkçe altyazı hazırdır.
- Oyun kapandıktan birkaç dakika sonra Feride'nin kendi başlattığı model kapatılır ve GPU belleği boşalır.
- Masaüstü kısayolu arkada çalışan Feride'nin penceresini açar; ikinci bir kopya başlatmaz.

**Masaüstü penceresi** (Feride Yoldaş kısayolu ya da `Feride.bat`):

- **Sohbet:** NPC konuştukça Türkçe kartlar akar. Kısa yol düğmeleri: Ne yapmalıyım? / Görevlerim: nerede kaldım? / Görevi anlat / Son konuşma / Hikâye özeti / Bu bölge.
- **Model:** Sohbetin üstündeki listede FerIDE'de ve Feride'de kurulu GGUF modelleri görünür. Kapalı bir modeli seçince yerel llama-server ile başlatılır; bellek yetmiyorsa Feride uyarır.
- **Görevler:** Görevlerin Türkçesi ve Feride ipucu. Her görevde "Nerede kalmıştım? Devam et" düğmesi var.
- **Günlük:** Olaylar, kitaplar ve NPC sözleri.
- **Ayarlar:** Model profilleri, çeviri, altyazı katmanı, ses, köprü teşhisi, eklenti kurulumu ve UESP bilgi tabanı güncellemesi.

**Oyun içi panel** (`/feride` ya da Ayarlar → Tuşlar → Feride Yoldas):

- **Sohbet:** Alttaki kutuya yazıp Enter'a basarsın; Feride'nin yanıtı panelin içinde canlı belirir.
- **Görev / Konuşma:** Uygulamanın çevirdiği metinler `/reloadui` (ya da `/feride kaydet`) sonrası Türkçe görünür. Canlı Türkçe altyazı katmanındadır.

**Oyun içi komutlar:**

| Komut | Ne yapar |
|---|---|
| `/feride <soru>`, `/fsor <soru>` | Oyundan soru sorar. |
| `/feride kaydet` | Verileri diske yazar, çevirileri yükler (`/reloadui`). |
| `/feride test`, `/feride durum` | Köprüyü dener, durumunu gösterir. |
| `/feride kopru gizli\|surekli\|kapat` | Şeridi boşta gizler, sürekli gösterir ya da kapatır. |
| `/feride kip 1\|2` | 1: dayanıklı (varsayılan), 2: HDR kapalıysa iki kat hızlı. |
| `/feride hucre <px>` | Hücre boyunu ayarlar (varsayılan 3). |
| `/feride harf sade` | ğ ş ı görünmezse sade harfe geçer. |

**Yerel ESO bilgi tabanı (UESP):**
- Döküm dumps.uesp.net'ten indirilir (wiki'nin `robots.txt`'i API ile toplu çekmeyi yasakladığı için resmi döküm kullanılır).
- `veri\bilgi\uesp.sqlite` dosyasında yalnızca `Online:` ve `Lore:` sayfaları tutulur: 2.400+ görev, 8.800+ lore, 30.000+ NPC ve 4.400+ yer.
- Görev sayfalarından görevi veren, bölge, hızlı yol tarifi, ayrıntılı anlatım ve günlük aşamaları çıkarılır. Feride oyundaki adımını bu aşamalarla eşleştirir ve spoiler vermeden şu anki ve sıradaki adımı söyler.
- Güncellemek için: Ayarlar → ESO bilgi tabanı, ya da `python -m feride_yoldas bilgi-indir`.

**Diğer komutlar:**
- `python -m feride_yoldas [baslat|kur|durum|demo|kopru-testi|bilgi-indir|model-baslat <ad>|baslangic ac|kapat|ayarla <anahtar> <değer>]`
- `demo`: oyun olmadan, örnek veri ve gerçek yerel modelle dener.

## Testler (oyun gerekmez)

```powershell
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m unittest discover -s tests -v
```

74 test oyun olmadan çalışır; GitHub Actions'ta her gönderimde Windows'ta da koşar:
- Eklenti gerçek Lua 5.1'de (lupa), ESO API'sini taklit eden katı bir ortamda yüklenir. Olmayan bir API ya da tanımsız bir global kullanılırsa test düşer.
- Şerit piksele çevrilip Python çözücüsüyle uçtan uca okunur: UI ölçekleri, hücre boyları, gürültü ve ölçülen HDR eğrisiyle.
- SavedVariables okuyucu, çeviri ve sohbet akışı (sahte yerel sunucuyla), altyazı kuralları, model yöneticisi, UESP ayrıştırıcı ve aşama eşleştirme, kurulum ve yerel sunucu güvenliği de test edilir.

## Oyunda deneme adımları

1. Karakter ekranında **Eklentiler** menüsünde "Feride Yoldas" açık olsun. Oyun açıkken güncellendiyse `/reloadui` yapın.
2. **Lua hata penceresi çıkmamalı.** Sol üst köşedeki şerit yalnızca veri giderken kısa anlarda görünür.
3. Feride'yi başlatın. Pencerede "Oyun: canlı" (yeşil) işaretini görmelisiniz. Oyunda `/feride test` → pencerede "Köprü testi alındı" çıkmalı.
4. Bir NPC ile konuşun: ekranın altında Türkçe altyazı belirmeli, NPC'den uzaklaşınca kaybolmalı ve kendiliğinden geri gelmemeli.
5. `/feride` → Sohbet → "Şimdi ne yapmalıyım?" yazın: yanıt panelin içinde akmalı.
6. Masaüstünde "Görevlerim: nerede kaldım?" düğmesine basın: görevler bölge bölge, şu anki aşamalarıyla özetlenmeli.
7. Sorun olursa Ayarlar → Veri köprüsü önizlemesine ve hata satırına bakın.

## Bilinen sınırlar

- Panelin Görev/Konuşma sekmelerinde Türkçe `/reloadui` sonrası gelir; canlı Türkçe altyazı katmanındadır. Bu, ESO sandbox'ının sınırıdır.
- Oyun "Pencereli (tam ekran)" ya da pencereli kipte olmalı (katmanlar ve ekran okuma için).
- ESO fontları `.slug` biçimindedir, eklenti font ekleyemez. Türkçe harfler yedek fontlarla görünür.
- 27B modelde ~7 token/sn hızla uzun yanıtlar 20–40 sn sürer. Çeviri için daha küçük bir modeli çeviri profiline atayın.

## Katkıda bulunanlar

Ayrıntı için [CONTRIBUTORS.md](CONTRIBUTORS.md).

- **Aytuğ Avcı** ([@avciaytug](https://github.com/avciaytug)): fikir, yön ve oyun içi testler.
- **Claude** (Anthropic, Claude Opus 5.5): mimari ve kod.
- **FerIDE**: Aytuğ'un yerel Türkçe yapay zekâ IDE'si. İlk deneme ve araştırma, Feride kişiliği, yerel model ve ses altyapısı.

Lisans: [MIT](LICENSE). Kurulumda isteğe bağlı indirilen UESP içeriği (CC BY-SA 2.5), llama.cpp (MIT) ve Gemma model ağırlıkları (Gemma kullanım koşulları) bu lisansın kapsamında değildir ve depoda yer almaz.

Kaynaklar:
- ESO bilgileri [UESP](https://en.uesp.net) wiki'sindendir (CC BY-SA 2.5); döküm depoda yoktur, kullanıcının bilgisayarına indirilir.
- The Elder Scrolls Online, ZeniMax Online Studios'un markasıdır. Bu proje resmî değildir ve ZeniMax ile bağlantısı yoktur.
