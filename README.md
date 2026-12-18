# Feride Yoldaş — Elder Scrolls Online için Türkçe yapay zekâ yol arkadaşı

[![testler](https://github.com/avciaytug/ProjectCompanionFerideonESO/actions/workflows/test.yml/badge.svg)](https://github.com/avciaytug/ProjectCompanionFerideonESO/actions/workflows/test.yml) [![Lisans: MIT](https://img.shields.io/badge/lisans-MIT-blue.svg)](LICENSE)

Feride, The Elder Scrolls Online'da (ESO) yanında yürüyen, Türkçe konuşan bir yol arkadaşıdır:

- Aktif görevini, adımlarını, hedeflerini, bulunduğun bölgeyi ve NPC konuşmalarını oyundan **canlı** bilir.
- NPC konuşmalarını ve seçenekleri oyunun üstünde **Türkçe altyazı** olarak gösterir.
- **Yetenek, şampiyon puanı (CP) ve eşya** bilgi kutularının altına Türkçesini ekler: ad, tür ve özellikler (zırh türü, zırh değeri, seviye; yetenekte kullanım süresi, hedef, menzil, süre, maliyet), açıklama, set bonusları, efsun, özellik ve hikâye metni. Sayılar karakterine göre güncel kalır. Oyundaki tüm setler (sende olmasa da) önceden çevrilir.
- Bir kez çevrilen metni yerel veritabanında saklar, **bir daha çevirmez**. Toplu çeviri oyunu takmasın diye oyun önde açıkken bekler.
- Oyun içinden (`/fsor <soru>` ya da panel) ve ayrı penceresinden onunla **Türkçe sohbet** edersin; görevde takıldığında ne yapacağını sorabilirsin.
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
6. Masaüstüne iki kısayol koyar: **ESO + Feride** (oyunu Feride ile birlikte açar) ve **Feride Yoldaş** (Feride penceresini açar). Windows açılışında hiçbir şey başlatılmaz.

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
| Feride → Oyun | **`FerideYoldas_Veri.lua`**: çeviriler, yetenek/eşya kalıpları ve Feride ipuçları eklenti klasörüne yazılır. | `/reloadui` sonrası |

Notlar:
- Ekran okuma OBS'nin pencere yakalamasıyla aynı yöntemdir: şerit görünürken ekrandan okunur, başka bir pencerenin altında kalırsa `PrintWindow` kullanılır.
- HDR açıkken arayüz grileri parlatılır (ölçüm: 85 → 223, 170 ve 255 → 255). Bu yüzden şerit varsayılan olarak yalnızca siyah/beyaz (kip 1) kodlanır.
- Yetenek ve eşya açıklamalarındaki sayılar karakterin gücüne göre değişir ("Deals 1096 Flame Damage"). Bu yüzden metin, sayıları `{1}`, `{2}`… yapılmış bir **kalıp** olarak bir kez çevrilir; eklenti bilgi kutusunu gösterirken güncel sayıları Türkçe kalıba yerleştirir. Kalıp kuralı Lua (`FY.Template`) ve Python (`hashing.template`) tarafında birebir aynıdır; testler denetler. Sayı yer tutucularını korumayan çeviri saklanmaz.

Klasörler:
- `addon/FerideYoldas/`: oyun eklentisi (yalnızca Lua ve `Bindings.xml`).
- `feride_yoldas/`: masaüstü uygulaması (yalnızca Python standart kütüphanesi). İçinde ekran yakalama ve çözücü, oyun durumu, çeviri kuyruğu, sohbet, model yöneticisi, UESP bilgi tabanı, oyun üstü katmanlar ve yerel arayüz (`web/`, 127.0.0.1) var.
- `tests/`: oyun gerektirmeyen testler.
- `veri/` (depoda yok): ayarlar, çeviri önbelleği, hikâye günlüğü, bilgi tabanı, indirilen modeller.

## Kullanım

**Oyunu "ESO + Feride" kısayoluyla açın (önerilen).** Feride penceresiz başlar ve oyunu Steam'den açar:

- Steam ve ESO başlatıcısı (yama, giriş) boyunca Feride bekler. Oyun penceresi açılınca köprü bağlanır.
- Çeviri modeli kapalıysa Ayarlar'da seçilen model (`modeller.ceviri_modeli`, ör. Gemma 4 26B-A4B) çeviri profilinin portunda kendiliğinden başlatılır. Belleğe sığmazsa yedek model (`modeller.ceviri_yedek`, ör. Gemma 4 12B) açılır. Gemma 4 26B-A4B her sözcükte modelin yalnızca küçük bir bölümünü kullanır: bu bilgisayarda 12B'den yaklaşık 2,7 kat hızlı çevirir (aynı 12 kalıp 12,8 sn'ye karşı 34,6 sn) ve oyunla paylaşılan belleği daha az yorar. Oyun ekranında "Feride hazır" bildirimi çıkar; ilk NPC konuşmasında Türkçe altyazı hazırdır.
- Bellek hesabında Windows'un sayfa dosyasını kendisi büyütebileceği de sayılır (başka büyük bir model açıkken boş bellek az görünür). Bu pay en çok RAM'in 2 katına kadar sayılır: belgelere göre 3 kat olsa da bu bilgisayarda bellek 2 katta bitmişti. Model açıldıktan sonra da en az 8 GB boş kalmalıdır, bilgisayar sınıra itilmez. Yetmezse Feride bir kez "belleği dolu" der ve oyun sürdükçe dakikada bir sessizce yeniden dener; bellek boşalınca model açılır. O arada çeviri işleri kaybolmaz, sırada bekler (model yüklenirken de).
- Sohbet modeli kapalıysa (ör. eski bir port) sohbeti çeviri modeli yanıtlar.
- Altyazı ve sohbet katmanları yalnızca oyun öndeyken görünür; görev çubuğunda yer almazlar.
- Oyun kapanınca Feride de kapanır; kendi başlattığı modeli de kapatır, GPU belleği boşalır. Bekleyen toplu çeviri (yeni yetenek, set, CP metinleri) varsa önce onu görünmeden bitirir (en çok 60 dk, `ceviri.oyun_sonrasi_dk`); ekran kartı bu sırada boştur.
- Bu sırada oyunu Steam'den (Feride'siz) yeniden açarsanız Feride hemen kapanır, yeni oyuna bağlanmaz. "ESO + Feride" ile açarsanız yeni oyuna bağlanır. Oyun hiç açılmazsa başlatıcı kapandıktan 90 sn sonra, en geç 15 dk sonra kapanır.
- Oyunu yormamak için: karakterin ve oyunun tüm yetenek/eşya/set/CP metinlerinin toplu çevirisi oyun önde açıkken bekler; oyun simge durumundayken, başka bir pencere öndeyken ya da oyun kapandıktan sonra sürer. Sürmekte olan toplu iş, oyuna dönünce bir saniye içinde bırakılır ve sıraya geri döner. Konuşma, görev, baktığın bilgi kutusu ve sohbet her zaman hemen çevrilir. Feride'nin başlattığı model sunucusu tek yuvayla, düşük işlemci ve ekran kartı önceliğiyle çalışır; sunucunun istem önbelleği kapalıdır (`--cache-ram 0`, sürüm tanıyorsa): açıkken her yeni metinle 8 GB'a kadar büyür ve oyun, 8080'deki 27B model ve 26B model birlikteyken Windows'un sanal belleğini bitirip modeli çökertmişti. Gemma 4'ün istem sonu kontrol noktaları da en çok 2 tanedir (`--ctx-checkpoints 2`; varsayılan 32 nokta 12B'de ~5,7 GB tutar, çeviride işe yaramaz). Başka büyük bir model açıkken bellek hesabı 26B'yi açmaz, küçük yedek modeli açar. Toplu çevirinin oyun açıkken de sürmesi için: `python -m feride_yoldas ayarla ceviri.oyunda_bekle false`.
- Bir kez çevrilen metin bir daha çevrilmez. Üç oturumda sayıları koruyan bir çevirisi çıkmayan kalıp bir daha denenmez (oyunda İngilizcesi kalır).
- Windows açılışında hiçbir şey başlamaz. Eski sürümden kalan açılış kısayolunu kaldırmak için: `python -m feride_yoldas baslangic kapat`.

Kısayollar silindiyse: Ayarlar → Oyunla birlikte başlatma → "Masaüstü kısayollarını oluştur", ya da `python -m feride_yoldas kisayollar`. Oyunu başka bir yoldan açmak için `python -m feride_yoldas ayarla oyun.baslatici "<exe ya da steam:// adresi>"`.

**Masaüstü penceresi** ("Feride Yoldaş" kısayolu; Feride zaten çalışıyorsa yalnızca penceresini açar, ikinci kopya başlatmaz):

- **Sohbet:** NPC konuştukça Türkçe kartlar akar. Kısa yol düğmeleri: Ne yapmalıyım? / Görevlerim: nerede kaldım? / Görevi anlat / Son konuşma / Hikâye özeti / Bu bölge.
- **Model:** Sohbetin üstündeki listede FerIDE'de ve Feride'de kurulu GGUF modelleri görünür. Kapalı bir modeli seçince yerel llama-server ile başlatılır; bellek yetmiyorsa Feride uyarır. Aynı ekran kartında başka bir model (ör. FerIDE'nin) uzun bir iş yaparken çeviri yavaşlar.
- **FerIDE'nin modeline dokunmaz:** FerIDE'nin kendi llama-server'ıyla çalışan ve Feride'nin başlatmadığı bir model sunucusuna (ör. FerIDE'nin 8080'deki sunucusu) Feride hiçbir iş göndermez; o sunucu listede de görünmez. FerIDE'nin önbelleği boşalırsa FerIDE'nin her adımı dakikalarca uzar. Sohbet ayarı böyle bir sunucuyu gösteriyorsa sohbet de Feride'nin kendi çeviri modelini kullanır.
- **Görevler:** Görevlerin Türkçesi ve Feride ipucu. Her görevde "Nerede kalmıştım? Devam et" düğmesi var.
- **Günlük:** Olaylar, kitaplar ve NPC sözleri.
- **Ayarlar:** Model profilleri, çeviri, altyazı katmanı, ses, köprü teşhisi, eklenti kurulumu, UESP bilgi tabanı güncellemesi, masaüstü kısayolları ve "Feride'yi kapat".

**Oyun içi panel** (`/feride` ya da Ayarlar → Tuşlar → Feride Yoldas):

- **Sohbet:** Alttaki kutuya yazıp Enter'a basarsın; Feride'nin yanıtı panelin içinde canlı belirir.
- **Görev / Konuşma:** Uygulamanın çevirdiği metinler `/reloadui` (ya da `/feride kaydet`) sonrası Türkçe görünür. Canlı Türkçe altyazı katmanındadır.

**Yetenek ve eşya bilgi kutuları:**

- Bir eşyanın ya da yeteneğin üstüne gelince oyunun kendi bilgi kutusunun altında, ince bir çizginin ardından Türkçesi görünür: altın renkte ad, altında açıklama ve set bonusları, en altta soluk renkte hikâye metni. Eşyalar (çanta, giyilenler, banka, ganimet, dükkân, lonca mağazası, posta, sohbet bağlantıları, set koleksiyonu), yanında açılan karşılaştırma kutuları (giydiğin eşya; oyun hangi yuvayı gösterdiğini `TOOLTIP_GAME_DATA_EQUIPPED_INFO` ile bildirir), yetenek penceresi (aktif yetenekler, biçim değişimleri, pasifler), hareket çubuğu ve şampiyon puanı (CP) penceresi (yıldızın adı, açıklaması ve şu anki bonusu) desteklenir.
- Adın altında özellik satırları hemen (model beklemeden) Türkçe yazılır: eşyada "Göğüs · Ağır zırh · Efsanevi · Stil: Göksel", "Zırh 2772 · Seviye 50 · Şampiyon puanı 160", köşelerdeki kısa yazılar ("Yeniden yapılmış · Bağlı", "Set koleksiyonunda yok: bağlarsan eklenir", "Takas süresi: 1 sa 57 dk"), efsun adı ve "Özellik: İlahi"; yetenekte "Kullanım süresi: Anında · Hedef: Alan · Menzil: 28 metre", süre, bekleme süresi ve maliyet. Türkçe adlar eklentideki sabit bir tablodan gelir (oyunun sabitleri adlarıyla aranır); tabloda olmayan yeni bir ad oyunun İngilizcesiyle görünür ve modele çevrilmek üzere hemen istenir.
- Çevirmen adları da Türkçeye çevirir ("Soul Trap" → "Ruh Tuzağı"); model bir adı İngilizce bırakırsa bir kez daha, açık talimatla çevrilir, yine aynı kalırsa özel ad sayılır. Önceki sürümün İngilizce bıraktığı adlar Feride açılınca yeniden sıraya girer. "Major/Minor" etkilerinin yanına Türkçesi yazılır: "Major Brutality (Büyük Vahşet)". BÜYÜK HARFLİ başlıklar cümle gibi çevrilip Türkçe kurala göre büyütülür.
- Oyuna girince eklenti karakterin giydiklerini, yeteneklerini, şampiyon puanlarını, çantasını ve bankasını, ardından koleksiyondaki tüm setleri tarar. Türkçesi olmayan metinleri oyunun kayıt dosyasına (SavedVariables) yazar; veri şeridi bu iş için kullanılmaz. Feride bunları oyun arkadayken ya da oyun kapandıktan sonra yerel modelle çevirir; görev ve konuşma çevirileri her zaman önce gelir.
- Türkçesi henüz olmayan kısımda "(Türkçesi hazırlanıyor...)" yazar ve o metin hemen öne alınır; tarama yüzünden toplu çeviri sırasında bekliyor olsa bile (toplu iş oyun öndeyken beklediği için) baktığın eşya ya da yetenek sıranın başına geçer. Hazır olan çeviriler `/reloadui` ya da sonraki girişte görünür; Feride bunu ekranda kısa bir bildirimle hatırlatır.
- Masaüstü penceresinde Ayarlar → Çeviri → "Yetenek ve eşya bilgi kutularını çevir" ile kapatılabilir. Oyunda `/feride kutu kapat` bilgi kutusundaki Türkçeyi gizler.

**Oyun içi komutlar:**

| Komut | Ne yapar |
|---|---|
| `/fsor <soru>`, `/feride <soru>` | Oyundan Feride'ye soru sorar (ör. görevde takıldığınızda: `/fsor bu görevde nereye gitmeliyim?`). Panel Sohbet sekmesinde açılır, yanıt orada görünür. |
| `/feride kaydet` | Verileri diske yazar, çevirileri yükler (`/reloadui`). |
| `/feride test`, `/feride durum` | Köprüyü dener, durumunu gösterir. |
| `/feride kopru gizli\|surekli\|kapat` | Şeridi boşta gizler, sürekli gösterir ya da kapatır. |
| `/feride kip 1\|2` | 1: dayanıklı (varsayılan), 2: HDR kapalıysa iki kat hızlı. |
| `/feride hucre <px>` | Hücre boyunu ayarlar (varsayılan 3). |
| `/feride harf sade` | ğ ş ı görünmezse sade harfe geçer. |
| `/feride kutu ac\|kapat` | Eşya ve yetenek bilgi kutularındaki Türkçeyi açar ya da kapatır (varsayılan açık). |

**Yerel ESO bilgi tabanı (UESP):**
- Döküm dumps.uesp.net'ten indirilir (wiki'nin `robots.txt`'i API ile toplu çekmeyi yasakladığı için resmi döküm kullanılır).
- `veri\bilgi\uesp.sqlite` dosyasında yalnızca `Online:` ve `Lore:` sayfaları tutulur: 2.400+ görev, 8.800+ lore, 30.000+ NPC ve 4.400+ yer.
- Görev sayfalarından görevi veren, bölge, hızlı yol tarifi, ayrıntılı anlatım ve günlük aşamaları çıkarılır. Feride oyundaki adımını bu aşamalarla eşleştirir ve spoiler vermeden şu anki ve sıradaki adımı söyler.
- Güncellemek için: Ayarlar → ESO bilgi tabanı, ya da `python -m feride_yoldas bilgi-indir`.

**Diğer komutlar:**
- `python -m feride_yoldas [baslat|kur|durum|demo|kopru-testi|bilgi-indir|model-baslat <ad>|kisayollar|kapat|baslangic ac|kapat|durum|ayarla <anahtar> <değer>]`
- `baslat --bekleyenler --pencere-yok`: oyun kapalıyken bekleyen yetenek/eşya/set/CP çevirilerini bitirir, çeviri modelini kapatıp kendisi de kapanır; bu sırada oyun açılırsa hemen kapanır.
- `baslat --oyunla --oyunu-ac --pencere-yok`: "ESO + Feride" kısayolunun yaptığı. `--oyunla` olmadan (ör. `Feride.bat`) Feride Ctrl+C ya da "Feride'yi kapat" ile kapanana dek çalışır.
- `kapat`: çalışan Feride'yi kapatır. `baslangic ac`: isterseniz Windows açılışında arka planda başlatır (varsayılan kapalı).
- `demo`: oyun olmadan, örnek veri ve gerçek yerel modelle dener.

## Testler (oyun gerekmez)

```powershell
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m unittest discover -s tests -v
```

152 test oyun olmadan çalışır; GitHub Actions'ta her gönderimde Windows'ta da koşar:
- Eklenti gerçek Lua 5.1'de (lupa), ESO API'sini taklit eden katı bir ortamda yüklenir. Olmayan bir API ya da tanımsız bir global kullanılırsa test düşer.
- Şerit piksele çevrilip Python çözücüsüyle uçtan uca okunur: UI ölçekleri, hücre boyları, gürültü ve ölçülen HDR eğrisiyle.
- Yetenek ve eşya bilgi kutuları: Lua ile Python kalıp kuralının 600+ rastgele metinde aynı sonucu verdiği, bilgi kutusuna sayıları yerine konmuş Türkçe satırların eklendiği, eksiklerin istendiği, tarama sırası ve parça parça gönderim, kanca hatasının oyunun bilgi kutusunu bozmadığı, toplu çeviride yer tutucu denetimi ve yeniden deneme; zırh, silah, kalkan ve takı özellik satırları, yetenek süre/menzil/alan/maliyet satırları, tabloda olmayan adın çeviriye gönderilmesi; İngilizce bırakılan adların yeniden çevrilmesi ve büyük harfli başlıklar.
- Karşılaştırma kutuları: oyunun doldurduğu kutulara o yuvada giyilen eşyanın Türkçesinin eklenmesi (oyun yuvaları hangi sırayla koyarsa koysun), oyunun kendi işleyicisinin bozulmaması, gizli kutuya satır eklenmemesi; köşe yazılarının (yeniden yapılmış, bağlı, koleksiyonda yok, takas süresi) ve stil adının Türkçesi.
- Şampiyon puanı ve set koleksiyonu bilgi kutuları; taramanın şampiyon puanlarını ve oyuncuda olmayan setleri de bulup veri şeridini kullanmadan kayıt dosyasına yazması; `/fsor` ile panelin Sohbet sekmesinde açılması ve sürümde bir kez gösterilen hatırlatma.
- Oyunu yormayan çeviri: toplu işlerin oyun öndeyken beklemesi, sürmekte olan toplu işin oyun öne gelince bırakılıp sıraya dönmesi, konuşma ve bakılan bilgi kutusunun beklememesi, toplu sırada bekleyen metnin bilgi kutusunda bakılınca öne alınması ve iki kez çevrilmemesi, istem önbelleğinin kapatılması ve kontrol noktalarının 2'yle sınırlanması (yalnızca tanıyan sunucu sürümünde), bozuk çeviri sayacının oturumlar arası saklanması; oyun kapanınca bekleyen çeviriyi bitirip kapanma (süre sınırı, model kapalıysa hemen), oyun Feride'siz yeniden açılınca kapanma ve yeni oyun için model başlatmama, "ESO + Feride" ile yeniden bağlanma, oyun kapalıyken bekleyenleri bitirip kapanma (`--bekleyenler`).
- FerIDE koruması: FerIDE'nin sunucusunun süreç bilgisinden tanınması, aynı model FerIDE'de açıksa onunkinin kullanılmaması, sohbetin ve çevirinin o sunucuya hiç istek göndermemesi.
- Model belleği ve kesintiler: sayfa dosyası payı hesabı (başka büyük model açıkken küçük modelin seçilmesi), oyun sürerken modelin yeniden denenmesi, model kapalıyken ya da yüklenirken işlerin korunması, sohbetin çeviri modeline düşmesi, baktığın eşyanın çevirisi hazır olunca gelen /reloadui bildirimi.
- SavedVariables okuyucu, çeviri ve sohbet akışı (sahte yerel sunucuyla), altyazı kuralları, model yöneticisi, UESP ayrıştırıcı ve aşama eşleştirme, kurulum, yerel sunucu güvenliği, masaüstü kısayolları, katman pencerelerinin tıklama geçiren stili ve "oyunla" kipinin kapanma kuralları da test edilir.

## Oyunda deneme adımları

1. Karakter ekranında **Eklentiler** menüsünde "Feride Yoldas" açık olsun. Oyun açıkken güncellendiyse `/reloadui` yapın.
2. **Lua hata penceresi çıkmamalı.** Sol üst köşedeki şerit yalnızca veri giderken kısa anlarda görünür.
3. Oyunu masaüstündeki "ESO + Feride" kısayoluyla açın. Oyuna girince ekranda kısa bir "Feride hazır" bildirimi çıkmalı. "Feride Yoldaş" kısayoluyla pencereyi açarsanız "Oyun: canlı" (yeşil) işaretini görmelisiniz. Oyunda `/feride test` → pencerede "Köprü testi alındı" çıkmalı.
4. Bir NPC ile konuşun: ekranın altında Türkçe altyazı belirmeli, NPC'den uzaklaşınca kaybolmalı ve kendiliğinden geri gelmemeli.
5. Sohbete `/fsor şimdi ne yapmalıyım?` yazın: panel Sohbet sekmesinde açılmalı, yanıt panelin içinde akmalı.
6. Çantada bir eşyanın üstüne gelin: bilgi kutusunun altında Türkçesi ya da "(Türkçesi hazırlanıyor...)" görünmeli; yanında açılan karşılaştırma kutusunda (giydiğin eşya) da. Feride "Baktığın eşya ve yeteneklerin Türkçesi hazır" (ya da "Yetenek ve eşya çevirileri hazır") deyince `/reloadui` yapın; Türkçe satırlar gelmeli.
7. Şampiyon puanı penceresinde bir yıldızın üstüne gelin: altında Türkçesi ya da "(Türkçesi hazırlanıyor...)" görünmeli.
8. Masaüstünde "Görevlerim: nerede kaldım?" düğmesine basın: görevler bölge bölge, şu anki aşamalarıyla özetlenmeli.
9. Oyunu kapatın: bekleyen toplu çeviri yoksa 15 sn içinde, varsa çeviri bitince Feride de kapanmalı (`python -m feride_yoldas kapat` "Çalışan Feride yok" demeli). Oyunu sonra Steam'den açarsanız Feride açılmamalı.
10. Sorun olursa Ayarlar → Veri köprüsü önizlemesine ve hata satırına, ya da `veri\feride.log` dosyasına bakın.

## Bilinen sınırlar

- Panelin Görev/Konuşma sekmelerinde ve yetenek/eşya bilgi kutularında Türkçe `/reloadui` sonrası gelir; canlı Türkçe altyazı katmanındadır. Bu, ESO sandbox'ının sınırıdır.
- Gamepad arayüzündeki bilgi kutuları ve CP yıldız kümelerinin (küme kapısı) bilgi kutusu henüz Türkçeleşmez. Oyunun kendi pencereleri (çanta listesindeki eşya adları, menü başlıkları) İngilizce kalır; Türkçe bilgi kutusunun altındadır.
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
