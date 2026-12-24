# Kurulum (Windows 11, PowerShell)

Gereken: [uv](https://docs.astral.sh/uv/), Git, en az 16 GB bellek. Önce depoyu indirin, sonraki komutları depo klasöründe çalıştırın:
```powershell
git clone https://github.com/bcancapar-spec/cancapar
```
```powershell
cd cancapar
```
Sunucu yalnız 1. ve 2. adımla da açılır; o durumda karar ve mevzuat resmi siteden aranır, olaydan arama kapalı kalır.

## 1. Program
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
Claude Code:
```powershell
claude mcp add hukuk --scope user -e "HUKUK_VERISETI_DIR=$env:USERPROFILE\.hukuk-mcp\veriseti" -- "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\hukuk-mcp.exe"
```
Claude Desktop: Ayarlar, Geliştirici, Yapılandırmayı Düzenle ile açılan dosyaya ekleyin ve `<kullanici>` yerine Windows kullanıcı adınızı yazın:
```json
{
  "mcpServers": {
    "hukuk": {
      "command": "C:\\Users\\<kullanici>\\.venvs\\hukuk-mcp\\Scripts\\hukuk-mcp.exe",
      "args": [],
      "env": { "HUKUK_VERISETI_DIR": "C:\\Users\\<kullanici>\\.hukuk-mcp\\veriseti" }
    }
  }
}
```
Uygulamayı tamamen kapatıp yeniden açın.

## 3. Karar arşivi (5,5 GB indirme, dizinlerle yaklaşık 23 GB)
İndirir ve her dosyayı özetiyle doğrular:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/hf_veri_seti_indir.py
```
Künye dizini:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/veriseti_indeksle.py
```
Kelime dizini (15 GB boş yer ister; 16 çekirdekli bilgisayarda 17 dakika sürdü):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/veriseti_kelime_dizini_kur.py
```

Sıradaki iki dosya aramayı hızlandırır; ikincisi olmadan daire verilmeyen aramada isabet de düşer. Önce Claude'u kapatın. Metin deposu (6,6 GB; kurulurken 10 GB boş yer ister, 4 dakika sürdü):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/metin_deposu_kur.py
```
Kök listesi (1,9 GB; kurulurken 4 GB boş yer ister, 5 dakika sürdü):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/kok_listesi_kur.py
```

## 4. Küçük model (yaklaşık 0,5 GB)
```powershell
uvx --from huggingface_hub hf download intfloat/multilingual-e5-small onnx/model.onnx onnx/tokenizer.json --revision 614241f622f53c4eeff9890bdc4f31cfecc418b3 --local-dir "$env:USERPROFILE\.hukuk-mcp\modeller\e5-indirme"
```
```powershell
Move-Item "$env:USERPROFILE\.hukuk-mcp\modeller\e5-indirme\onnx" "$env:USERPROFILE\.hukuk-mcp\modeller\multilingual-e5-small-614241f"
```

## 5. BİLGE (isteğe bağlı; Intel grafik birimi ve 5 GB boş bellek ister)
Önce [model sayfasında](https://huggingface.co/BILGEM-AI/Bilge-embedding-1B) koşulları kendi hesabınızla kabul edin, sonra giriş yapıp indirin (2,5 GB):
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

## 6. Mevzuat listesi
Resmi siteden 6 saniye arayla yaklaşık 60 istekle alınır. Son iki tür, yürürlükten kalkmış kanun ve KHK listesidir (818, 765, KHK 556 gibi):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/mevzuat_katalog_kur.py --tur KANUN --tur KHK --tur CB_KARARNAME --tur MULGA --tur MULGA_KHK
```

Kararlarda en çok anılan kanunların metnini önceden almak isteğe bağlıdır (205 kanun, 10 saniye arayla en az 35 dakika). Alınmamış kanunun metni ilk gerektiğinde kendiliğinden gelir. Site durdurursa araç da durur; ertesi gün aynı komut kaldığı yerden sürer:
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/mevzuat_besle.py
```

Olaydan maddeye giden dizin ilk olay aramasında kendiliğinden kurulur (yaklaşık 40 saniye); ayrı komut gerekmez.

## 7. Önceki sürümden geçiş
Claude'u kapatın, depo klasöründe yeni kodu alın ve 1. adımdaki kurulum komutunu yineleyin:
```powershell
git pull
```
0.2.0 ve öncesinin kurulum belgesi yürürlükten kalkmış kanunların listesini almıyordu. Bir kez çalıştırın (yaklaşık 10 istek):
```powershell
& "$env:USERPROFILE\.venvs\hukuk-mcp\Scripts\python.exe" tools/mevzuat_katalog_kur.py --tur MULGA --tur MULGA_KHK
```
Madde dizini yeni sürümde ilk olay aramasında kendiliğinden yeniden kurulur.

0.1 sürümünde metin deposu ve kök listesi yoktu; 3. adımın son iki komutunu çalıştırın. Başka dosyayı yeniden kurmak gerekmez.

## 8. Denetim
Claude'a "kaynak durumunu göster" deyin. `kaynak_durumu` hangi parçanın açık, hangisinin neden kapalı olduğunu söyler. Sonra olayı anlatın: "Müvekkilim ... Bu olaya yakın Yargıtay kararlarını bul ve kullanacağımız kararları teyit et."

## Veri klasörünün izni
Her şey `%USERPROFILE%\.hukuk-mcp` altındadır. Klasörü yalnız kendi hesabınıza açmak için:
```powershell
icacls "$env:USERPROFILE\.hukuk-mcp" /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "SYSTEM:(OI)(CI)F"
```
