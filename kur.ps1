# Feride Yoldaş — Elder Scrolls Online için Türkçe yapay zekâ yol arkadaşı: SIFIRDAN KURULUM (Windows)
#
#   irm https://raw.githubusercontent.com/avciaytug/ProjectCompanionFerideonESO/main/kur.ps1 | iex
#
# Yönetici izni GEREKTİRMEZ. Her adımdan önce onay sorar; hiçbir şey sizden habersiz indirilmez/kurulmaz:
#   1) Feride dosyaları (GitHub'dan) → %LOCALAPPDATA%\FerideYoldas  (güncellemede veri\ klasörü korunur)
#   2) Python 3.12 (yoksa winget ile, kullanıcı kapsamında)
#   3) ESO eklentisi → Belgeler\Elder Scrolls Online\live\AddOns\FerideYoldas
#   4) Yerel model: çalışan bir llama-server / FerIDE modelleri varsa onlar; yoksa llama.cpp (Vulkan) +
#      Gemma 4 12B (Q4_K_M, ~7 GB, unsloth/gemma-4-12b-it-GGUF) — SHA-256 doğrulamalı
#   5) Yerel ESO bilgi tabanı: UESP wiki'sinin resmi dökümü (~190 MB, CC BY-SA 2.5)
#   6) Masaüstü/Başlat menüsü kısayolu ve Windows açılışında arka planda başlatma (oyunu bekler;
#      ESO açılınca çeviri modeli kendiliğinden başlar), 7) Feride'yi başlatma
#
# İsteğe bağlı ortam değişkenleri:
#   FERIDE_YOLDAS_HEDEF   kurulum klasörü (varsayılan: %LOCALAPPDATA%\FerideYoldas)
#   FERIDE_YOLDAS_EVET    1 ise tüm sorulara "evet" (gözetimsiz kurulum)
#   FERIDE_YOLDAS_ATLA    atlanacak adımlar, virgülle: python,eklenti,model,bilgi,kisayol,baslangic,baslat
#   FERIDE_YOLDAS_MODEL   indirilecek GGUF dosyası (varsayılan: gemma-4-12b-it-Q4_K_M.gguf)
#   FERIDE_YOLDAS_KAYNAK  yerel depo klasörü (kur.bat bunu verir; o zaman GitHub'dan indirilmez)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
# Python çıktısı (Türkçe karakterli yollar) doğru okunsun
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'

$Repo = 'avciaytug/ProjectCompanionFerideonESO'
$ModelRepo = 'unsloth/gemma-4-12b-it-GGUF'
$ModelDosya = if ($env:FERIDE_YOLDAS_MODEL) { $env:FERIDE_YOLDAS_MODEL } else { 'gemma-4-12b-it-Q4_K_M.gguf' }
$Evet = $env:FERIDE_YOLDAS_EVET -eq '1'
$Atla = @(($env:FERIDE_YOLDAS_ATLA -split ',') | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })
$Basliklar = @{ 'User-Agent' = 'FerideYoldas-kurulum' }

function Baslik([string]$t) { Write-Host ''; Write-Host "== $t ==" -ForegroundColor Yellow }
function Bilgi([string]$t) { Write-Host "  $t" }
function Uyari([string]$t) { Write-Host "  ! $t" -ForegroundColor DarkYellow }
function Tamam([string]$t) { Write-Host "  + $t" -ForegroundColor Green }

function Sor([string]$soru, [string]$adim) {
    if ($Atla -contains $adim) { Bilgi "($adim adımı atlandı)"; return $false }
    if ($Evet) { Bilgi "$soru -> evet"; return $true }
    $c = Read-Host "  $soru [E/h]"
    return ($c -eq '' -or $c -match '^(e|evet|y|yes)$')
}

function Indir([string]$url, [string]$hedefDosya) {
    # curl.exe (Windows 10+) büyük dosyada hızlıdır ve yarıda kalan indirmeyi sürdürür
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -L --fail --retry 3 -C - -A 'FerideYoldas-kurulum' -o $hedefDosya $url
        if ($LASTEXITCODE -ne 0) { throw "İndirilemedi: $url (curl $LASTEXITCODE)" }
    } else {
        Invoke-WebRequest -Uri $url -OutFile $hedefDosya -Headers $Basliklar -UseBasicParsing
    }
}

function Sha256Dogrula([string]$dosya, [string]$beklenen) {
    if (-not $beklenen) { Uyari "Sağlama toplamı bilinmiyor, doğrulama atlandı: $(Split-Path $dosya -Leaf)"; return }
    $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $dosya).Hash.ToLower()
    if ($h -ne $beklenen.ToLower()) { Remove-Item -LiteralPath $dosya -Force; throw "SHA-256 tutmadı: $(Split-Path $dosya -Leaf)" }
    Tamam "SHA-256 doğrulandı: $(Split-Path $dosya -Leaf)"
}

Write-Host 'Feride Yoldaş kurulumu — Elder Scrolls Online için Türkçe yapay zekâ yol arkadaşı' -ForegroundColor Cyan
if ($env:OS -ne 'Windows_NT') { throw 'Feride Yoldaş yalnızca Windows içindir (ESO ekran köprüsü Windows API kullanır).' }

# ---------------------------------------------------------------- 1) dosyalar
Baslik '1/7 Feride dosyaları'
$kaynak = $null
if ($env:FERIDE_YOLDAS_KAYNAK -and (Test-Path (Join-Path $env:FERIDE_YOLDAS_KAYNAK 'feride_yoldas\__main__.py'))) {
    $kaynak = (Resolve-Path $env:FERIDE_YOLDAS_KAYNAK).Path.TrimEnd('\')
}
if ($env:FERIDE_YOLDAS_HEDEF) { $Hedef = $env:FERIDE_YOLDAS_HEDEF }
elseif ($kaynak) { $Hedef = $kaynak }  # yerel depodan çalıştırıldıysa yerinde kur
else { $Hedef = Join-Path $env:LOCALAPPDATA 'FerideYoldas' }
New-Item -ItemType Directory -Force -Path $Hedef | Out-Null
$Hedef = (Resolve-Path $Hedef).Path.TrimEnd('\')

if (-not $kaynak) {
    $gecici = Join-Path $env:TEMP ("feride-yoldas-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $gecici | Out-Null
    $zip = Join-Path $gecici 'kaynak.zip'
    Bilgi "GitHub'dan indiriliyor: $Repo"
    Invoke-WebRequest -Uri "https://github.com/$Repo/archive/refs/heads/main.zip" -OutFile $zip -Headers $Basliklar -UseBasicParsing
    Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $gecici 'acilan') -Force
    $kaynak = (Get-ChildItem (Join-Path $gecici 'acilan') -Directory | Select-Object -First 1).FullName
}
if ($kaynak -ne $Hedef) {
    # veri\ (ayarlar, çeviriler, günlük, modeller, bilgi tabanı) asla silinmez ya da üzerine yazılmaz
    robocopy $kaynak $Hedef /MIR /XD veri __pycache__ .git /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Dosyalar kopyalanamadı (robocopy $LASTEXITCODE)" }
}
Tamam "Feride klasörü: $Hedef"
Set-Location $Hedef

# ---------------------------------------------------------------- 2) Python
Baslik '2/7 Python 3.12'
function Bul-Python {
    $adaylar = @()
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { $adaylar += ,@($py.Source, '-3.12') }
    $adaylar += ,@((Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'), '-3.12')
    $adaylar += ,@((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'), '')
    $p = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($p -and $p.Source -notmatch 'WindowsApps') { $adaylar += ,@($p.Source, '') }
    foreach ($a in $adaylar) {
        if (-not (Test-Path $a[0])) { continue }
        $argv = @()
        if ($a[1]) { $argv += $a[1] }
        $argv += @('-c', 'import sys, tkinter, sqlite3; assert sys.version_info >= (3, 10); print(sys.executable)')
        try { $out = & $a[0] @argv 2>$null } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -Last 1).Trim() }
    }
    return $null
}
$PyExe = Bul-Python
if (-not $PyExe) {
    Uyari 'Uygun Python bulunamadı (3.10+ ve tkinter gerekli).'
    if (Sor 'Python 3.12 winget ile (yalnızca bu kullanıcı için) kurulsun mu?' 'python') {
        $wg = Get-Command winget.exe -ErrorAction SilentlyContinue
        if (-not $wg) { throw "winget yok. Python 3.12'yi python.org adresinden kurup bu betiği yeniden çalıştırın." }
        & $wg.Source install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
        $PyExe = Bul-Python
    }
    if (-not $PyExe) { throw 'Python kurulamadı. Python 3.12 kurup betiği yeniden çalıştırın.' }
}
Tamam "Python: $PyExe"
function Feride { & $PyExe -m feride_yoldas @args }

# Ortam raporu: live=..., llama=..., model=... satırları
$Ortam = @{ live = ''; llama = ''; model = @() }
foreach ($satir in (Feride ortam)) {
    $k, $v = $satir -split '=', 2
    if ($k -eq 'model') { $Ortam.model += $v } elseif ($k) { $Ortam[$k] = $v }
}

# ---------------------------------------------------------------- 3) ESO eklentisi
Baslik '3/7 ESO eklentisi'
$live = $Ortam.live
if (-not $live) {
    Uyari 'ESO klasörü bulunamadı (Belgeler\Elder Scrolls Online\live). Oyunu bir kez açıp kapattıktan sonra: Feride Ayarlar > ESO klasörü.'
} else {
    Bilgi "ESO klasörü: $live"
    if (Sor 'FerideYoldas eklentisi AddOns klasörüne kurulsun mu? (varsa yedeklenip güncellenir)' 'eklenti') {
        Feride kur --evet
        if ($LASTEXITCODE -ne 0) { Uyari 'Eklenti kurulamadı.' } else { Tamam 'Eklenti kuruldu (oyun açıksa /reloadui yapın).' }
    }
}

# ---------------------------------------------------------------- 4) yerel model
Baslik '4/7 Yerel yapay zekâ modeli'
$calisan = $false
try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/v1/models' -TimeoutSec 3; $calisan = $true } catch { }
if ($calisan) {
    Tamam '127.0.0.1:8080 üzerinde çalışan bir model sunucusu bulundu; Feride onu kullanacak.'
    $hizli = ($Ortam.model | Where-Object { $_ -match 'gemma-4-12b' } | Select-Object -First 1)
    if ($hizli -and $Ortam.llama) {
        if (Sor "Çeviriler için hızlı model '$hizli' oyun açılınca kendiliğinden başlatılsın mı?" 'model') {
            Feride ayarla modeller.ceviri_modeli "$hizli" | Out-Null
            Tamam "Çeviri modeli: $hizli (oyun açılınca 8082 portunda başlar, oyun kapanınca kapanır)"
        }
    }
} else {
    $modelSayisi = $Ortam.model.Count
    $llama = $Ortam.llama
    if ($modelSayisi -gt 0 -and $llama) {
        $secim = ($Ortam.model | Where-Object { $_ -match 'gemma-4-12b' } | Select-Object -First 1)
        if (-not $secim) { $secim = $Ortam.model[0] }
        Bilgi "$modelSayisi kurulu model bulundu (FerIDE ya da Feride klasörü). llama-server: $llama"
        if (Sor "Varsayılan model '$secim' olsun mu? (Feride açılışta kendisi başlatır; sonra sohbetteki Model menüsünden değiştirebilirsiniz)" 'model') {
            Feride ayarla modeller.otomatik "$secim" | Out-Null
            Tamam "Varsayılan model: $secim"
        }
    } else {
        Uyari 'Yerel model ya da llama-server bulunamadı.'
        if (Sor "llama.cpp (Vulkan) ve $ModelDosya (~7 GB, $ModelRepo) indirilsin mi?" 'model') {
            $llamaDir = Join-Path $Hedef 'veri\llama'
            $modelDir = Join-Path $Hedef 'veri\modeller'
            New-Item -ItemType Directory -Force -Path $llamaDir, $modelDir | Out-Null
            if (-not (Test-Path (Join-Path $llamaDir 'llama-server.exe'))) {
                $surumler = Invoke-RestMethod -Uri 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15' -Headers $Basliklar
                $varlik = $null
                foreach ($s in $surumler) {
                    $varlik = $s.assets | Where-Object { $_.name -match '-bin-win-vulkan-x64\.zip$' } | Select-Object -First 1
                    if ($varlik) { Bilgi "llama.cpp $($s.tag_name): $($varlik.name)"; break }
                }
                if (-not $varlik) { throw 'llama.cpp Vulkan paketi bulunamadı.' }
                $lzip = Join-Path $llamaDir $varlik.name
                Indir $varlik.browser_download_url $lzip
                $ozet = $null
                if ($varlik.digest -and $varlik.digest -like 'sha256:*') { $ozet = $varlik.digest.Substring(7) }
                Sha256Dogrula $lzip $ozet
                Expand-Archive -LiteralPath $lzip -DestinationPath $llamaDir -Force
                Remove-Item -LiteralPath $lzip -Force
            }
            $modelYol = Join-Path $modelDir $ModelDosya
            $agac = Invoke-RestMethod -Uri "https://huggingface.co/api/models/$ModelRepo/tree/main" -Headers $Basliklar
            $kayit = $agac | Where-Object { $_.path -eq $ModelDosya } | Select-Object -First 1
            if (-not $kayit) { throw "$ModelRepo içinde $ModelDosya yok." }
            if (-not ((Test-Path $modelYol) -and ((Get-Item $modelYol).Length -eq $kayit.size))) {
                Bilgi ("Model indiriliyor ({0:N1} GB)…" -f ($kayit.size / 1GB))
                Indir "https://huggingface.co/$ModelRepo/resolve/main/$ModelDosya" $modelYol
            }
            $sha = $null
            if ($kayit.lfs -and $kayit.lfs.oid) { $sha = $kayit.lfs.oid }
            Sha256Dogrula $modelYol $sha
            Feride ayarla modeller.otomatik ([IO.Path]::GetFileNameWithoutExtension($ModelDosya)) | Out-Null
            Tamam 'Model hazır; Feride açılışta kendisi başlatır.'
        } else {
            Uyari 'Model kurulmadı. LM Studio, Ollama ya da llama-server gibi OpenAI uyumlu yerel bir sunucuyu Feride Ayarlar > Yerel model kısmından tanıtabilirsiniz.'
        }
    }
}

# ---------------------------------------------------------------- 5) bilgi tabanı
Baslik '5/7 Yerel ESO bilgi tabanı (UESP)'
$bilgiVar = Test-Path (Join-Path $Hedef 'veri\bilgi\uesp.sqlite')
if ($bilgiVar) { Tamam 'Bilgi tabanı zaten kurulu (güncellemek için: Feride Ayarlar > ESO bilgi tabanı).' }
elseif (Sor 'UESP wikisinin resmi dökümü (~190 MB) indirilip yerel bilgi tabanı kurulsun mu? (~4 dk)' 'bilgi') {
    Feride bilgi-indir
    if ($LASTEXITCODE -ne 0) { Uyari 'Bilgi tabanı kurulamadı; sonra Feride Ayarlar > ESO bilgi tabanı ile deneyebilirsiniz.' }
}

# ---------------------------------------------------------------- 6) kısayollar
Baslik '6/7 Kısayollar'
if (Sor 'Masaüstü ve Başlat menüsüne "Feride Yoldaş" kısayolu eklensin mi?' 'kisayol') {
    $sh = New-Object -ComObject WScript.Shell
    $yerler = @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('Programs')) ''))
    foreach ($y in $yerler) {
        $lnk = $sh.CreateShortcut((Join-Path $y 'Feride Yoldaş.lnk'))
        $lnk.TargetPath = Join-Path $Hedef 'Feride.bat'
        $lnk.WorkingDirectory = $Hedef
        $lnk.WindowStyle = 7
        $lnk.Description = 'Feride Yoldaş — ESO için Türkçe yol arkadaşı'
        $lnk.Save()
    }
    Tamam 'Kısayollar eklendi.'
}
if (Sor 'Feride Windows açılışında arka planda (penceresiz) başlasın mı? Oyunu bekler; ESO açılınca çeviriler hazır olur.' 'baslangic') {
    Feride baslangic ac
    if ($LASTEXITCODE -eq 0) { Tamam 'Windows açılışında başlatma açık (kapatmak: Feride Ayarlar > Otomatik hazırlık).' }
}

# ---------------------------------------------------------------- 7) başlat
Baslik '7/7 Başlat'
Write-Host ''
Write-Host 'Kurulum tamam. Oyunda: karakter ekranındaki Eklentiler menüsünde "Feride Yoldas" açık olsun; oyunda /feride yazın.' -ForegroundColor Cyan
Write-Host "Yardım ve oyun içi deneme adımları: $Hedef\README.md"
if (Sor 'Feride şimdi başlatılsın mı?' 'baslat') {
    Start-Process -FilePath (Join-Path $Hedef 'Feride.bat') -WorkingDirectory $Hedef -WindowStyle Minimized
}
