# Hukukçular için: kurulum ve kullanım

Yapay zeka bilmeniz gerekmez. Bir meslektaşınıza dosya anlatır gibi yazarsınız; program kararı ve kanun maddesini bulur, resmi metinle karşılaştırır, bağlantısını verir.

**Hazırlayan: Av. Bayram Can Çapar.** Ücretsizdir, kaynak kodu açıktır.

## Bu nedir
Claude, ChatGPT ve Gemini, sohbet ettiğiniz yapay zeka programlarıdır. Tek başına bırakıldıklarında karar numarası uydurabilirler. Bu eklenti onlara resmi mevzuat ve karar sitesinde arama yaptırır, buldukları künyeyi ve alıntıyı resmi metinle sınatır.

Sekreterinize kütüphane anahtarı vermek gibi düşünün: önce ezberden konuşuyordu, şimdi rafa gidip bakıyor ve size sayfayı gösteriyor. Son okuma yine sizindir.

## Kurulum: hangi uygulamayı kullanıyorsunuz?
Gerekenler: Windows 11 (Windows 10'da denenmedi), internet ve şu uygulamalardan birinde hesap.

| Uygulama | Kurulum |
|---|---|
| Claude Desktop | Aşağıdaki üç adım ya da tek cümle (Code sekmesi) |
| ChatGPT masaüstü uygulaması | Tek cümle (Codex) |
| Google Antigravity | Tek cümle |
| Gemini CLI | Tek cümle |
| ChatGPT ya da Gemini, tarayıcı ve telefon | Kullanılamaz; bilgisayardaki programı başlatamazlar |

### Tek cümleyle
Bilgisayarınızdaki uygulamayı açın. Claude Desktop'ta **Code** sekmesine, ChatGPT masaüstünde **Codex** bölümüne, Antigravity'de ya da Gemini CLI'de yeni bir sohbete şunu yapıştırın:

> https://github.com/bcancapar-spec/cancapar/blob/main/KURULUM.md sayfasındaki "Yapay zekaya kurdurma" bölümünü izleyerek programı bu bilgisayara kur. Bitince çalıştığını göster, sonra karar arşivinin kurulumunu başlat.

Uygulama komutlardan önce izninizi sorar; onaylayarak ilerleyin. Bitince uygulamayı tamamen kapatıp açın, yeni bir sohbette "Hukuk eklentisinin durumunu göster" yazın.

Codex ile arama yaptık, Gemini CLI ile bağlantıyı gördük, Antigravity'nin kaydı okuduğunu gördük. ChatGPT ve Antigravity pencerelerinde baştan sona denemedik. Takılırsa çıkan iletiyi aynı sohbete yapıştırın.

### Claude Desktop'ta üç adım

1. **Claude Desktop'ı kurun.** https://claude.com/download adresinden indirin, açın, hesabınızla girin.
2. **Eklentiyi indirin:** [hukuk-mcp.mcpb](https://github.com/bcancapar-spec/cancapar/releases/latest/download/hukuk-mcp.mcpb). Dosyaya çift tıklamayın; Windows bu dosya türünü tanımaz.
3. **Claude'a ekleyin.** Claude'da **Settings** (ayarlar), sonra **Extensions** (uzantılar) sayfasını açın. İndirdiğiniz dosyayı fareyle bu sayfanın üstüne sürükleyin ve **Install** (yükle) düğmesine basın.

Sürüklemek olmazsa aynı sayfada **Advanced settings**, **Install Extension** yolundan dosyayı seçin. Bazı sürümlerde Extensions sayfası **Settings**, **Desktop app** altındadır. Claude eklentinin kendi mağazasından gelmediğini söyleyebilir; bu doğrudur, dosya bu projenin sayfasından gelir.

İlk açılışta gereken parçalar kendiliğinden iner (yaklaşık 650 MB yer). Birkaç dakika bekleyin, sonra yeni bir sohbet açıp yazın:

> Hukuk eklentisinin durumunu göster.

Claude eklentiyi ilk kullanışında izin sorar; **Always allow** (her zaman izin ver) seçin. Cevap geliyorsa kurulum bitmiştir. Bu haliyle kararlar ve kanunlar resmi siteden aranır.

## İsteğe bağlı: karar arşivi
Sohbete şunu yazın:

> Karar arşivini kur.

Yaklaşık 11 milyon karar, arama modelleri ve temel kanunlar bilgisayarınıza iner ve hazırlanır (yaklaşık 10 GB indirme). Böylece programı yazanın kullandığı sistemin aynısı kurulur. Bundan sonra anahtar kelime aramadan, olayı anlatarak karar bulursunuz.

- Gereken: en az 16 GB bellek, 33 GB boş disk. Yetmiyorsa program başlamadan söyler.
- İkinci sıralama modeli (TÜBİTAK BİLGE) yalnız Intel grafik birimi olan bilgisayara iner ve arama sırasında 5 GB boş bellek ister. Biri yoksa arama küçük modelle çalışır. Kuran, modelin [lisansını](https://bilge.gov.tr/license) kabul etmiş olur.
- Süre internetinize ve bilgisayarınıza bağlıdır; birkaç saat sürebilir. Güçlü bir bilgisayarda (16 çekirdek, 32 GB bellek) indirmeden sonraki hazırlık 25 dakika, kanun metinlerinin alınması yaklaşık 35 dakika sürer. Bu sırada çalışmaya devam edebilirsiniz.
- Bilgisayar kapanır ya da internet kesilirse iş, uygulamayı sonraki açışınızda kaldığı yerden sürer.
- Ne durumda olduğunu görmek için: "Karar arşivi ne durumda?"

## Nasıl sorulur
Kelime değil **olay** yazın: kim kime ne yaptı, ne zaman, karşı taraf ne diyor, siz ne istiyorsunuz. Tarihi yazmak önemlidir; program maddenin o gün yürürlükte olup olmadığına bakar.

Kopyalayıp kendi olayınıza göre değiştirebilirsiniz:

> Müvekkilimin üst katındaki dairenin banyosundan iki yıldır su sızıyor, tavanı ve parkeleri çürüdü. Üst kat maliki "tesisat eski, bina ortak giderinden yapılsın" diyor, tamir ettirmiyor. Hem sızıntının giderilmesini hem zararını istiyoruz. Hangi maddelere dayanabiliriz? Benzer Yargıtay kararlarını bul, kullanacaklarımızı teyit et, bağlantılarını da ver.

> Müvekkilim Mart 2025'te ikinci el araç aldı. Kilometresinin düşürüldüğü sonradan ortaya çıktı, satıcı "bilmiyordum" diyor. Hangi maddelere dayanabiliriz? Benzer Yargıtay kararlarını bul ve kullanacaklarımızı teyit et.

> Müvekkilim sekiz yıl çalıştığı işyerinden performansı düşük denilerek çıkarıldı. Savunması alınmadı, yazılı uyarı yok. İşe iade için dayanak maddeleri ve emsal kararları çıkar.

> Kiracı iki aydır kirayı eksik yatırıyor, sözleşme 2021 tarihli. Tahliye için izlenecek yolu, maddeleri ve güncel kararları göster.

> Karşı tarafın dilekçesinde şu karar var: Yargıtay 3. Hukuk Dairesi, E. ..., K. ..., tarih ... Bu karar gerçekten var mı? Dilekçedeki alıntı kararda geçiyor mu?

> TBK 344. maddede 1 Haziran 2018 tarihinde "tüketici fiyat endeksindeki" ibaresi var mıydı? Kanıtını göster.

> Planlı Alanlar İmar Yönetmeliği'nde bahçe mesafesini hangi madde düzenliyor? Metnini ve bağlantısını ver.

Karar numarası sorulan örnek ayrıca değerlidir: karşı tarafın dilekçesindeki uydurma kararı yakalamanıza yardım eder. Program kararı bulamazsa "yok" demez, BELİRSİZ yazar; kararın aslını karşı taraftan isteyin.

## Cevapta neye bakılır
1. **Bağlantı.** Her kararın ve maddenin yanında `mevzuat.adalet.gov.tr` adresi olmalıdır. Tıklayın, resmi sayfa açılır. Bağlantısı olmayan karara güvenmeyin.
2. **KANIT satırı.** Program künyeyi ve alıntıyı sınadıktan sonra şunlardan birini yazar:

| Yazan | Anlamı |
|---|---|
| DOĞRULANDI | Künye veya alıntı resmi metinde aynen var |
| KISMEN DOĞRULANDI | Bir bölümü tutuyor; hangisinin tutmadığı yazılıdır |
| HATALI | Resmi metinde yok ya da o tarihte öyle değildi |
| BELİRSİZ | Program karar veremedi; kendiniz bakın |

3. **Mevzuat uyarısı.** Olay aramasında kararın yanında, dayandığı kanunun yürürlükten kalkıp kalkmadığı ve maddesinin karardan sonra değişip değişmediği yazar. Bu yalnız uyarıdır; değişikliğin sonucu etkileyip etkilemediğine siz bakarsınız.
4. **Kararın kendisi.** DOĞRULANDI, kararın gerçek olduğunu gösterir; sizi haklı çıkardığını göstermez. Dilekçeye koymadan önce kararı okuyun.

Cevapta KANIT yoksa yazın: "Kullandığın kararları ve maddeleri tek tek teyit et, kanıtını göster."

## Ne yapmaz
- Hukuki görüşün yerine geçmez ve dosyayı sizin yerinize değerlendirmez.
- Her kararı bulamaz. "Bulunamadı" demesi, kararın olmadığı anlamına gelmez.
- Yönetmelik, tebliğ ve genelge metinleri bilgisayara topluca inmez; adını söyleyince resmi siteden tek tek alınır. Taranmış genelge görüntüden okunur, sayıları resmi belgeden denetleyin.
- Doğru maddeyi her zaman ilk sıralarda getirmez: 72 deneme olayının 59'unda uygulanacak madde ilk beş önerideydi. Karşılaştırma listesini yapay zeka hazırladı, avukat denetiminden geçmedi.
- Henüz gerçek dosyalarda uzun süreli denenmedi.

## Gizlilik
- **Sohbete yazdığınız her şey, kullandığınız uygulamayı işleten şirkete gider** (Claude için Anthropic, ChatGPT için OpenAI, Antigravity ve Gemini için Google). Müvekkil adı, T.C. kimlik numarası, dosya numarası, adres yazmayın. "Müvekkilim", "satıcı", "işveren" yeterlidir.
- Eklenti olay anlatımını resmi siteye göndermez; yalnız hukuki terimleri gönderir.
- Eklentinin yapımcısına hiçbir bilgi gitmez. Karar arşivi kendi bilgisayarınızda durur.

## Sorun çıkarsa
| Belirti | Yapılacak |
|---|---|
| Uygulama eklentiyi kullanmadan cevap veriyor | "Hukuk eklentisini kullanarak ara" yazın |
| "Durduruldu, bekleyin" diyor | Resmi site sık isteği sınırlıyor; birkaç dakika sonra yineleyin |
| Araçlar görünmüyor ya da uzantı açılmıyor | Uygulamayı tamamen kapatıp açın; ilk indirme yarıda kalmış olabilir |
| Arşiv kurulumu durdu | Sebebi cevapta yazar; "Karar arşivini kur" yazınca kaldığı yerden sürer |

Eklenti kendiliğinden güncellenmez. Yeni sürümde dosyayı yeniden indirip aynı yere sürükleyin ya da kurulum cümlesini yeniden yapıştırın; arşiv yeniden inmez.

## Bir meslektaşınıza nasıl anlatırsınız
> "Olayı normal cümlelerle yazıyorsun. Benzer kararları ve dayanacağın maddeyi buluyor, yanına resmi sitenin bağlantısını koyuyor. En çok hoşuma giden şu: bir kararın gerçekten var olup olmadığını ve alıntının metinde geçip geçmediğini söylüyor. Emin değilse 'belirsiz' diyor. Son okuma yine sende."

Gösterirken sırayla şu üçünü yapın; beş dakika yeter:
1. Bildiğiniz bir olayı isim vermeden yazın, çıkan karardaki bağlantıya tıklayıp resmi sayfayı açın.
2. Var olan bir kararın numarasını bir rakam değiştirerek sorun; program "bu künyeyle karar bulunamadı" der ve BELİRSİZ yazar.
3. TBK 344 örneğini yapıştırın; maddenin 2018'deki haliyle bugünkü hali arasındaki farkı gösterir.

---
hukuk-mcp © 2026 Av.Bayram Can ÇAPAR (MIT LİSANSI), https://github.com/bcancapar-spec/cancapar
