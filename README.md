# hukuk-mcp

Avukatın kendi bilgisayarında çalışan Türk hukuku araştırma sunucusu (MCP). Olayı kendi cümlelerinizle anlatırsınız; sistem 11 milyon kararlık yerel arşivde yakın kararları bulur ve o kararların dayandığı kanun maddelerini resmi metniyle getirir. Dilekçeye girecek künyeyi ve alıntıyı resmi metinden teyit eder.

**Hazırlayan: Av. Bayram Can Çapar.** © 2026, MIT lisansı.

Sürüm 0.7.0. Windows 11'de geliştirildi ve denendi. Projenin amacı, kararları, ölçümleri ve yanlış çıkanları: [`SUREC.md`](SUREC.md).

## Aynı sistemi kurun
Windows 11 ve şu uygulamalardan biri gerekir: Claude, ChatGPT masaüstü, Google Antigravity ya da Gemini CLI.

**Tek cümleyle.** Claude Desktop'ın Code sekmesine, ChatGPT masaüstünde Codex'e, Antigravity'ye ya da Gemini CLI'ye yapıştırın:

> https://github.com/bcancapar-spec/cancapar/blob/main/KURULUM.md sayfasındaki "Yapay zekaya kurdurma" bölümünü izleyerek programı bu bilgisayara kur. Bitince çalıştığını göster, sonra karar arşivinin kurulumunu başlat.

Komutlar için izin sorulur; onaylayın. Bitince uygulamayı kapatıp açın.

**Claude Desktop'ta komutsuz.**
1. [hukuk-mcp.mcpb](https://github.com/bcancapar-spec/cancapar/releases/latest/download/hukuk-mcp.mcpb) dosyasını indirin (çift tıklamayın). [Claude Desktop](https://claude.com/download)'ta Settings, Extensions sayfasına sürükleyin, Install'a basın.
2. Birkaç dakika sonra yeni bir sohbette yazın: **Karar arşivini kur.**

**Kullanım.** Olayınızı isim vermeden, bir meslektaşınıza anlatır gibi yazın. Örnek:

> Müvekkilimin üst katındaki dairenin banyosundan iki yıldır su sızıyor, tavanı ve parkeleri çürüdü. Üst kat maliki "tesisat eski, bina ortak giderinden yapılsın" diyor, tamir ettirmiyor. Hem sızıntının giderilmesini hem zararını istiyoruz. Hangi maddelere dayanabiliriz? Benzer Yargıtay kararlarını bul, kullanacaklarımızı teyit et, bağlantılarını da ver.

Bu örnek karar arşivinde denendi (25 Aralık 2026): gelen ilk 10 kararın en az dokuzu üst kattan su sızmasıyla ilgiliydi, önerilen maddelerin başında Kat Mülkiyeti Kanunu 19 ve 23 vardı.

Karar arşivi geliştiricinin kullandığı sistemi kurar: 11 milyon kararlık arşiv, arama dizinleri, Türk hukuku için eğitilmiş anlam modeli, 205 temel kanun ve Intel grafik birimi olan bilgisayarda BİLGE. Program GitHub'dan, arşiv ve modeller Hugging Face'ten, kanunlar resmi siteden iner. Yaklaşık 10 GB indirme, 33 GB boş disk ve en az 16 GB bellek ister; birkaç saat sürebilir. Arşivi kurmazsanız karar ve kanunlar resmi siteden aranır.

Adım adım anlatım ve örnek sorular: [`HUKUKCULAR-ICIN.md`](HUKUKCULAR-ICIN.md).

> Resmi bir kurumla bağlantısı yoktur ve hukuki tavsiye vermez. Bulunan karar **adaydır**; dilekçeye yalnız `ictihat_dogrula` ile teyit edilen ve sizin okuduğunuz karar girmelidir.

## Ne yapar
- **Olaydan karar arama.** Anahtar kelime yerine olay anlatımı. Daire bilinmiyorsa olayın yoğunlaştığı daireleri kendisi bulur.
- **Olaydan maddeye.** Aynı arama, olaya uygulanabilecek maddeleri de önerir. Dayanağı iki yerdedir: bulunan kararların andığı maddeler ve resmi madde metni. Olay tarihi verilirse maddenin o gün yürürlükte ve aynı olup olmadığı yazılır.
- **Teyit.** Künye (daire, esas, karar, tarih) ve alıntı resmi metinle karşılaştırılır. Belirsiz durumda "doğru" demez; `BELIRSIZ` ya da `KISMI` döner.
- **Kanıt.** Sohbetteki model bir kararı ya da kanun maddesini kullanmadan önce resmi metne karşı sınar ve sonucu avukata kanıtıyla sunar: resmi sayfa, metnin alındığı zaman, resmi metinden ilgili bölüm, belgenin parmak izi (SHA-256).
- **Yeni kararlar.** Arşivde olmayan yeni kararlar aynı aramada resmi siteden de aranır. Arşivin sonucu hazırsa cevap beklemez; yeni kararların kalanı arka planda okunur ve arama tekrarlanınca gelir.
- **Güncel karar tercihi.** Yakınlığı benzer kararlardan yeni tarihli Yargıtay ve Danıştay kararı öne alınır. Eski karar elenmez.
- **Mevzuat uyarısı.** Kararın dayandığı madde karardan sonra değişmiş ya da kanun kalkmışsa sonuçta yazılır. Emin olunamayan yerde "belirlenemedi" denir; karar elenmez.
- **Mevzuat.** Kanun, KHK ve Cumhurbaşkanlığı Kararnamesi maddeleri fıkra ve bent düzeyinde, yürürlük bilgisiyle gelir. Yönetmelik, tebliğ, Cumhurbaşkanı kararı ve genelge adıyla ya da resmi site bağlantısıyla, Cumhurbaşkanlığı genelgesi sayısıyla da ("2026/9 sayılı genelge") istenir ve metni resmi siteden alınır. Madde numarası bilinmiyorsa belge içinde konuyla aranır ("maaş haczi oranı"). Kanun numarasıyla, adıyla ya da kısaltmasıyla istenir ("6098", "Türk Medeni Kanunu", "TMK"). Yürürlükten kalkmış kanunlar da atıftaki yazımıyla bulunur ("818 sayılı Borçlar Kanunu", "765 sayılı TCK", "556 sayılı KHK") ve yürürlükte olmadıkları cevapta yazılır. Maddeden yapılan alıntı sınanır; olay tarihi verilirse maddenin o gün aynı olup olmadığı söylenir.
- **Resmi bağlantı.** Bedesten kimliği taşıyan her kararın yanında `mevzuat.adalet.gov.tr` adresi bulunur.

## Nasıl çalışır
1. Aday kararlar iki yoldan aranır: hukuki terimlerle kelime dizininde, olay anlatımıyla 5,8 milyon gerekçeli kararın anlam dizininde. İki liste tek sırada birleşir, ilk 190 karar aday olur.
2. Adaylar, Türk hukuku için eğitilmiş küçük bir modelle anlatıma yakınlığa göre sıralanır.
3. Öne çıkan 40 kararı daha büyük Türkçe model (BİLGE) de okur; iki modelin puanı birlikte sayılır. Bu adım Intel grafik birimi ve 5 GB boş bellek ister; yoksa atlanır, arama küçük modelle sürer.
4. Bulunan kararların andığı maddeler sayılır, resmi madde metinleriyle birlikte sıralanır ve en çok 8 madde önerilir. Metni yerelde olmayan kanun aynı aramada resmi siteden alınır (en çok iki kanun).
5. Sohbetteki model kararları okur, ilgisizleri eler; dilekçeye girecek olanlar resmi metinle teyit edilir.

## Kanıt örneği
Soru: 2018'deki bir kira uyuşmazlığında "tüketici fiyat endeksi" sınırı yazılabilir mi? Model `mevzuat_getir` aracını `mevzuat="6098"`, `madde="344"`, `fikra="1"`, `tarih="01.06.2018"`, `alinti="tüketici fiyat endeksindeki"` ile çağırır. Dönen `kanit` metni (kısaltılarak; maddeden alınan bölüm, uygulama notları ve sınır uyarısı çıkarıldı):

```
KANIT: HATALI
Dayanak: TÜRK BORÇLAR KANUNU (6098), madde 344, 1. fıkra
Alıntı: resmi metinde birebir var
Neden: Bu ibare 01.06.2018 tarihinde yoktu; o tarihte "üretici fiyat endeksindeki artış" yazıyordu.
01.06.2018 tarihindeki hal: Madde bu tarihten sonra değişti: 7161 (01.01.2019). Bugünkü metin o tarihin metni değildir.
Resmi kaynak: Adalet Bakanlığı mevzuat sistemi, https://mevzuat.adalet.gov.tr/mevzuat/103273; belge 103273
Metnin alındığı zaman: 22.12.2026 21:29
Resmi belgenin parmak izi (SHA-256): e4692517000746c9fbc707cad2310327fdfdf60173f8857863315fc9eeea33ef
```

Kanıt metnin varlığını gösterir; kararın iddiayı desteklediğini göstermez. Kararı okumak avukatın işidir.

## Araçlar (11)
| Konu | Araçlar |
|---|---|
| İçtihat | `ictihat_ara`, `ictihat_ara_coklu`, `ictihat_getir`, `ictihat_icinde_ara`, `ictihat_dogrula`, `ictihat_onbellekte_ara` |
| Mevzuat | `mevzuat_ara`, `mevzuat_getir`, `mevzuat_durum` |
| Genel | `teyit_defteri`, `kaynak_durumu` |

Araçların tam sözleşmesi: [`docs/arac-sozlesmesi.json`](docs/arac-sozlesmesi.json).

## Kurulum
Üç yol var:
- **Claude Desktop, tek dosya:** `hukuk-mcp.mcpb` dosyasını Settings, Extensions sayfasına sürükleyin. Python kurmanız gerekmez.
- **Tek cümle:** kurulumu Claude Code'a, ChatGPT masaüstüne (Codex), Google Antigravity'ye ya da Gemini CLI'ye yaptırın; cümle yukarıdadır.
- **Elle:** [`KURULUM.md`](KURULUM.md).

Karar arşivi ve modeller pakette yoktur. Kurulumdan sonra sohbete "karar arşivini kur" yazınca kaynaklarından iner ve arka planda hazırlanır.

## Gizlilik
- Olay anlatımı resmi siteye gönderilmez; yalnız hukuki terimler gider. T.C. kimlik numarası, e-posta, telefon veya IBAN içeren sorgu hiç gönderilmez.
- Sorgular günlüğe yazılmaz. Teyit defteri alıntının metnini değil, yalnız özetini (SHA-256) tutar.
- **Sohbet uygulamanız ayrıdır.** Yazdığınız metin ve araç sonuçları, kullandığınız sohbet uygulamasının sağlayıcısına (Anthropic, OpenAI ya da Google) gider. Müvekkil adı ve dosya numarası yazmayın.

## Resmi siteye karşı kurallar
İstekler 6 saniye arayla yapılır. Site 429 ya da 403 verirse veya doğrulama sayfası gösterirse sistem durur ve bunu söyler. Engel aşılmaya çalışılmaz; vekil sunucu ve tarayıcı taklidi yoktur.

## Ölçümler
72 olay kullanıldı. Her anlatım, gerçek bir kararın olay bölümünden günlük dille yazıldı; aranan, o kararın kendisidir. Set ayrıca yayımlandı: [`Cancapar/cancapar`](https://huggingface.co/datasets/Cancapar/cancapar) (CC BY 4.0).

| Ölçüm | Sonuç |
|---|---|
| Aranan karar ilk 10'da, daire ve yıl verilince | 48 olayın 29'u (yalnız küçük modelle 26'sı) |
| 0.5.0, aranan karar ilk sırada / ilk 10'da, daire verilmeden, bütün set | 72 olayın 11'i / 22'si (0.4.0'ın yöntemiyle 9'u / 23'ü) |
| 0.5.0, gerçek dilekçelerde dayanılan karar ilk 10'da, yalnız metin verilerek | 294 sorunun 37'si (0.4.0'ın yöntemiyle 22'si) |
| Uygulanacak madde ilk 5'te, yöntemin seçildiği olaylar | 48 olayın 38'i |
| Uygulanacak madde ilk 5'te, ayrı tutulan olaylar | 24 olayın 21'i |
| 0.5.0, ortalama arama süresi, yalnız yerel arşiv (72 olay, daire verilmeden) | 18,9 saniye, en uzun 30,3 |
| Resmi site de aranırken ilk cevap (5 olay) | 30-43 saniye (önce 50-60) |
| Aynı aramanın tekrarı, arka plandaki okuma bittikten sonra (5 olay) | 2-4 saniye |

0.5.0'ın kazancı her yerde aynı değildir. Dilekçe metniyle aramada belirgindir. Yayımlanan 72 olayda ilk 10 değişmedi: eski yöntemin ayarlandığı 48 olayda 19'dan 15'e indi, kalan 24 olayda 4'ten 7'ye çıktı. Dilekçe soruları avukatın dosyalarından alındığı için yayımlanmadı. 294 sorunun çoğunda aranan karar hiç aday olmuyor; en büyük eksik budur. Eski yöntemin sayıları aynı modellerle yapılan benzetimdir ([`docs/olay-olcum-5.json`](docs/olay-olcum-5.json)).

Süreler Intel Core Ultra 7 255H işlemcili, 32 GB bellekli bir dizüstünde, başka işler de çalışırken ölçüldü. Resmi siteye 6 saniyede bir istek yapılır; bu yüzden cevap bütün yeni kararları beklemez, kalanlar arka planda okunur.

"Uygulanacak madde" anahtarını kararın gerekçesini ve resmi metni okuyan yapay zeka hazırladı; avukat denetiminden geçmedi ([`docs/olay-madde-anahtari.json`](docs/olay-madde-anahtari.json)).

Bir avukat 8 olayda ilk 3 kararı puanladı: 24 kararın 11'i doğrudan emsal, 9'u kısmen ilgili, 4'ü ilgisizdi. Örnek küçüktür; başka olaylarda sonuç farklı olabilir.

Mevzuat alıntı sınaması 212 kanun metninde ölçüldü (`tools/teyit_olc.py`, 24 Aralık 2026): 6.241 doğru alıntının tamamı bulundu; bozulan 6.241, sayısı değiştirilen 1.640 ve başka maddeye yazılan 6.057 alıntının tamamı reddedildi.

Önceden yazılan bazı şartlar geçilemedi. Ayrıntı `docs/olay-olcum-1.json`, `docs/olay-olcum-3.json` ve `docs/bedesten-ilgi-1.json`, hız ve aday seçimi ölçümleri `docs/olay-olcum-4.json` ve `docs/olay-secim-3.json` dosyalarındadır.

## Bilinen sınırlar
- Arşivde Danıştay kararları Mart 2025'e, Yargıtay kararları Ocak 2026'ya, istinaf ve ilk derece kararları Mayıs 2026'ya kadardır. Sonrası yalnız resmi siteden, sınırlı sayıda gelir.
- Mevzuatta bugünkü metin vardır. Maddenin olay tarihinden sonra değiştiği söylenir, ama eski metin yalnız resmi belgede yazılıysa gösterilir; yazılı değilse uydurulmaz.
- Önerilen madde de adaydır: bulunan kararlar olaya uymuyorsa maddeler de uymaz. Yeni çıkan kanunların maddeleri, onlara dayanan karar az olduğu için geride kalabilir.
- "Ek Geçici Madde" başlıklı maddeler (en çok 5434 ve eski 506 sayılı Kanunda) tek tek getirilemez. Başka maddeye karıştırılmaz; metin uyarı taşır.
- Yönetmelik, tebliğ ve genelgenin metni pakette yoktur; istenince resmi siteden alınır. Tebliğ adlarının yerel listesi eksiktir, listede olmayan ad sitede aranır. Yalnız sayfa görüntüsü olan belgeler yazı tanımayla okunur ve uyarı taşır.
- "Karar bulunamadı" kararın olmadığını göstermez.
- ChatGPT'nin ve Gemini'nin tarayıcı ve telefon uygulamalarında kullanılamaz; onlar bilgisayardaki programı başlatmaz.
- Codex (ChatGPT masaüstüyle aynı ayarı kullanır) ve Gemini CLI kendi programlarıyla denendi: ilkinde arama ve madde getirme çalıştı, ikincisi sunucuya bağlandı. Antigravity'nin kendi programı kaydı okudu; hesapla giriş gerektirdiği için araç çağrısı denenmedi. ChatGPT ve Antigravity pencerelerinde baştan sona deneme yapılmadı.
- Testler yalnız Windows'ta, Python 3.13 ve 3.14 ile çalıştırıldı.

## Emek ve atıf
Bu çalışma Av. Bayram Can Çapar'ın eseridir; kod onun yönetiminde yapay zeka aracıyla yazıldı (ayrıntı [`SUREC.md`](SUREC.md)). Sunucunun başarılı her cevabı `yapimci` alanında şu satırı taşır ve sohbetteki modelden bunu cevabın sonunda bir kez göstermesi istenir:

```
hukuk-mcp © 2026 Av.Bayram Can ÇAPAR (MIT LİSANSI), https://github.com/bcancapar-spec/cancapar
```

Satır dilekçe metnine yazılmaz. Atıf bilgisi [`CITATION.cff`](CITATION.cff), yapay zeka araçlarına not [`AGENTS.md`](AGENTS.md) dosyasındadır.

## Lisans ve kaynaklar
- Kod: MIT ([`LICENSE`](LICENSE)). Üçüncü taraf bildirimi: [`NOTICE`](NOTICE).
- Karar arşivi: [`mrfg/turkish-court-decisions`](https://huggingface.co/datasets/mrfg/turkish-court-decisions) (CC0). Bu depoda dağıtılmaz.
- Küçük model: [`Cancapar/cancapar`, `e5-hukuk`](https://huggingface.co/Cancapar/cancapar/tree/main/e5-hukuk) (MIT). [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small) modeli yalnız açık karar arşiviyle eğitilerek hazırlandı.
- Anlam dizini: [`Cancapar/cancapar`](https://huggingface.co/datasets/Cancapar/cancapar) veri setinden iner. Yalnız vektör taşır, karar metni taşımaz.
- **Built with Bilge** (Bilge ile geliştirilmiştir): [`BILGEM-AI/Bilge-embedding-1B`](https://huggingface.co/BILGEM-AI/Bilge-embedding-1B), lisans https://bilge.gov.tr/license. Modelin 8 bite çevrilmiş hali [`Cancapar/cancapar`](https://huggingface.co/Cancapar/cancapar) deposundan, lisans metniyle birlikte iner. TÜBİTAK bu projeyi hazırlamamış, denetlememiş ve onaylamamıştır.

Kod içindeki "TASARIM" atıfları yayımlanmayan iç tasarım belgesinedir.
