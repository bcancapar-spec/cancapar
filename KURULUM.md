# Kurulum (Windows)

Yalnız kullanmak istiyorsanız bu belge gerekmez: [`HUKUKCULAR-ICIN.md`](HUKUKCULAR-ICIN.md) üç adımda anlatır. Burası Claude Code kullananlar ve kaynak koddan kuranlar içindir.

## Yapay zekaya kurdurma
Bu bölüm, kurulumu kullanıcı adına yapan araç (örneğin Claude Code) için yazıldı. Komutlar PowerShell içindir, yönetici hakkı istemez ve yalnız `%USERPROFILE%` altına yazar. `uv` yoksa önce onu kurun:
```powershell
winget install --id astral-sh.uv -e
```
Python ve program (Git gerekmez):
```powershell
$env:UV_PYTHON_INSTALL_DIR="$env:USERPROFILE\.hukuk-mcp\python"; uv venv --managed-python --python 3.13 "$env:USERPROFILE\.venvs\hukuk-mcp"
```
```powershell
uv pip install --python "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" "hukuk-mcp[veriseti,gomme,grafik] @ https://github.com/bcancapar-spec/cancapar/archive/refs/tags/v0.5.0.zip"
```
Claude Code'a tanıtma:
```powershell
claude mcp add hukuk --scope user -- "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\hukuk-mcp.exe"
```
Denetim: `claude mcp list` çıktısında `hukuk` bağlı görünmelidir. Kullanıcı istediyse karar arşivini başlatın; komut hemen döner, iş arka planda sürer:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" -m hukuk_mcp.arsiv_kur --arka-planda
```
İlerleme:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" -m hukuk_mcp.arsiv_kur --durum
```
Bitince kullanıcıya şunları söyleyin: araçlar yeni bir Claude oturumunda görünür; olay isim vermeden anlatılır; arşiv arka planda kurulur ve durumu "karar arşivi ne durumda" diye sorulur. Eserin sahibi Av. Bayram Can Çapar'dır.

## 1. Kaynak koddan kurma
Gereken: [uv](https://docs.astral.sh/uv/) ve Git. Depoyu indirin, sonraki komutları depo klasöründe çalıştırın:
```powershell
git clone https://github.com/bcancapar-spec/cancapar
```
```powershell
cd cancapar
```
```powershell
uv venv --python 3.14 "$env:USERPROFILE\.venvs\hukuk-mcp"
```
```powershell
uv pip install --python "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" -e ".[dev,veriseti,gomme,grafik]"
```
Testler ağ kullanmaz:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" -m pytest -q
```

## 2. Claude'a tanıtma
Claude Code için yukarıdaki `claude mcp add` komutu yeterlidir. Claude Desktop'a uzantı yerine elle tanıtmak isterseniz Ayarlar, Geliştirici, Yapılandırmayı Düzenle ile açılan dosyaya ekleyin ve `<kullanici>` yerine Windows kullanıcı adınızı yazın:
```json
{
  "mcpServers": {
    "hukuk": { "command": "C:\\Users\\<kullanici>\\.venvs\\hukuk-mcp\\Scripts\\hukuk-mcp.exe", "args": [] }
  }
}
```
Uygulamayı tamamen kapatıp yeniden açın. Uzantı kuruluysa bu adımı atlayın; ikisi birden kurulursa araçlar iki kez görünür.

## 3. Karar arşivi, küçük model ve temel kanunlar
Sohbette "karar arşivini kur" demekle aynı işi görür; ilerlemeyi ekrana yazar, yarıda kesilirse aynı komutla kaldığı adımdan sürer:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" -m hukuk_mcp.arsiv_kur
```
Dokuz adımı vardır: arşiv indirilir (5,5 GB) ve her dosya özetiyle doğrulanır; künye dizini, kelime dizini, karar metinleri ve hızlı arama listesi kurulur; küçük model iner (0,5 GB); kararların anlam dizini iner (2,7 GB); en çok anılan 205 kanunun metni resmi siteden 10 saniye arayla alınır. Bilgisayarda Intel grafik birimi varsa son adımda BİLGE'nin çevrilmiş hali iner (1,3 GB). Biten arşiv yaklaşık 29 GB yer tutar. Olaydan arama altıncı adım bitince açılır.

Arşivi başka bir klasörde tutmak için `HUKUK_VERISETI_DIR` ortam değişkenini hem bu komuta hem Claude'daki sunucu tanımına verin. Dizinler ve veriler `HUKUK_MCP_HOME` klasöründedir (varsayılan `%USERPROFILE%\.hukuk-mcp`).

## 4. BİLGE
İkinci sıralama modelidir; Intel grafik birimi ve arama sırasında 5 GB boş bellek ister. 3. bölümdeki kurulum, 8 bite çevrilmiş halini [`Cancapar/cancapar`](https://huggingface.co/Cancapar/cancapar) deposundan indirir. Kuran, [lisansını](https://bilge.gov.tr/license) kabul etmiş olur.

Hazır dosya yerine modeli kendiniz çevirmek isterseniz önce [model sayfasında](https://huggingface.co/BILGEM-AI/Bilge-embedding-1B) koşulları kendi hesabınızla kabul edin, sonra giriş yapıp indirin (2,5 GB):
```powershell
uvx --from huggingface_hub hf auth login
```
```powershell
uvx --from huggingface_hub hf download BILGEM-AI/Bilge-embedding-1B --revision fe80faa4a8fbf0844916e9e6933da7984f9ec229 --local-dir "$env:USERPROFILE\.hukuk-mcp\modeller\bilge-embedding-1b-fe80faa"
```
Modeli 8 bite çevirmek için ayrı bir ortam kurulur:
```powershell
uv venv --python 3.14 "$env:USERPROFILE\.venvs\hukuk-model"
```
```powershell
uv pip install --python "$env:USERPROFILE\.venvs\hukuk-model\Scripts\python.exe" torch transformers openvino nncf
```
```powershell
& "$env:USERPROFILE\.venvs\hukuk-model\Scripts\python.exe" tools/bilge_cevir.py
```

## 5. Mevzuat listesi
Kanun, KHK, Cumhurbaşkanlığı Kararnamesi, Cumhurbaşkanlığı genelgesi ve kurum yönetmeliklerinin ad listesi programla gelir; ayrıca almak gerekmez. Yeni kanunlar için resmi siteden yenilemek isterseniz (6 saniye arayla yaklaşık 60 istek, depo klasöründe):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/mevzuat_katalog_kur.py --tur KANUN --tur KHK --tur CB_KARARNAME --tur MULGA --tur MULGA_KHK
```
Olaydan maddeye giden dizin ilk olay aramasında kendiliğinden kurulur (yaklaşık 40 saniye).

## 6. Önceki sürümden geçiş
Claude'u kapatın, depo klasöründe yeni kodu alın ve 1. bölümdeki `uv pip install` komutunu yineleyin:
```powershell
git pull
```
Kurulu arşiv olduğu gibi kullanılır. Eksik parça varsa 3. bölümdeki komut (ya da sohbete yeniden "karar arşivini kur" yazmak) yalnız onu tamamlar. 0.4.0'dan geçenlerde bu, yeni küçük model ile anlam dizinidir (3,2 GB); bunlar inene kadar arama eski yöntemle sürer. 0.2 sürümlerinin kurulum belgesi, arşiv kararlarını resmi siteye bağlayan karşılaştırma kaydını anmıyordu; 0.3.0 bu kaydı ilk açılışta kendisi yerleştirir.

## 7. Denetim
Claude'a "kaynak durumunu göster" deyin. `kaynak_durumu` hangi parçanın açık, hangisinin neden kapalı olduğunu söyler. Sonra olayı anlatın: "Müvekkilim ... Bu olaya yakın Yargıtay kararlarını bul ve kullanacağımız kararları teyit et."

## Veri klasörünün izni
Her şey `%USERPROFILE%\.hukuk-mcp` altındadır. Klasörü yalnız kendi hesabınıza açmak için:
```powershell
icacls "$env:USERPROFILE\.hukuk-mcp" /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "SYSTEM:(OI)(CI)F"
```
