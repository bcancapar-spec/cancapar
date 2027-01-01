# Amaç ve çalışma süreci

Bu belge hukuk-mcp'nin neden yapıldığını, hangi kararlarla ve hangi sırayla kurulduğunu, neyin ölçüldüğünü, neyin işe yaramadığını anlatır.

**Hazırlayan: Av. Bayram Can Çapar.** Amacı, tasarım kararları, kabul şartları ve hukuki değerlendirme ona aittir. Kod, testler ve ölçümler onun yönetiminde yapay zeka aracıyla (Claude Code) yazıldı. © 2026, MIT lisansı.

## 1. Amaç

Bir avukat araştırmaya anahtar kelimeyle değil, olayla başlar: "Müvekkilimin kiracısı taahhüt verdi, çıkmıyor." Sohbet eden yapay zeka araçları bu cümleyi anlar ama iki tehlike taşır: var olmayan bir kararı gerçekmiş gibi gösterebilir, kanunun eski ya da değişmiş metnini bugünkü metin gibi aktarabilir. Yanlış künye ya da yanlış madde dilekçeye girerse bedelini müvekkil öder.

Kurulmak istenen sistem şudur:

1. Olay kendi cümleleriyle anlatılır, benzer kararlar bulunur.
2. Bulunan her karar ve madde resmi metinle karşılaştırılır.
3. Karşılaştırmanın sonucu, avukatın kendi gözüyle denetleyebileceği bir **kanıtla** sunulur: resmi sayfanın adresi, metnin alındığı zaman, resmi metinden alınan bölüm, belgenin parmak izi.
4. Sistem avukatın kendi bilgisayarında çalışır.

## 2. İlkeler

| İlke | Neden | Sistemdeki karşılığı |
|---|---|---|
| Yanlış "doğrulandı" demek, "bulamadım" demekten pahalıdır | Yanlış teyit dilekçeye girer; bulunamayan karar yalnız zaman kaybettirir | Emin olunmayan her durumda `KISMI` ya da `BELIRSIZ` döner |
| Teyit yalnız resmi metinle yapılır | Yerel arşiv üçüncü kişinin derlemesidir | Arşiv yalnız aday bulur; künye ve alıntı resmi metinden denetlenir |
| Ölçüt, testin geçmesi değil sistemin çalışmasıdır | Geçen test, uygulamada çalışmayan bir araç için anlam taşımaz | Her değişiklik uygulamanın başlattığı komutla gerçek veride denenir |
| Kabul şartı ölçümden önce yazılır | Sonuç görüldükten sonra konan şart her sonucu başarı gösterir | Geçilemeyen şartlar da bu belgede yazılıdır |
| Resmi sitenin sınırına uyulur | Engel aşmak hem doğru değildir hem erişimi kapatır | İstekler aralıklıdır; 429, 403 ya da doğrulama sayfasında durulur |
| Özgünlük | Başka projelerden kod kopyalanmadı | İncelenen depolardan yalnız fikir alındı; arayüz atıfları `NOTICE` dosyasındadır |
| Gizlilik | Olay anlatımı müvekkil bilgisi taşıyabilir | Anlatım resmi siteye gitmez; sorgu günlüğe, alıntı deftere yazılmaz |

## 3. Çalışma biçimi

Her adım aynı sırayla yürüdü: önce ihtiyaç ve kural yazıldı, sonra test, sonra kod. Test geçince değişiklik gerçek veride denendi. Deneme çoğu zaman testin görmediği bir kusur çıkardı; kusur önce teste, sonra koda işlendi. Dışarıya etkisi olan her adımda (indirme, resmi siteye istek, yayın) ve saklama biçimi gibi seçimlerde karar Av. Çapar'dan alındı.

## 4. Süreç

### 18 Aralık 2026: inceleme, tasarım, çekirdek
- Türk hukuku için yazılmış açık kaynak araçlar okundu. İncelenenlerin hiçbirinde künye ve alıntıyı resmi metinle karşılaştırıp kayda geçirme temel kural yapılmamıştı. Sistemin merkezine bu kondu.
- Tasarım belgesi yazıldı; karar arama, belge getirme, künye ve alıntı teyidi, teyit defteri kuruldu.
- Resmi sitenin davranışı 29 istekle ölçüldü. Yaklaşık 3,6 saniye aralıkla 24. istekte site durdurdu. Aralık 6 saniyeye çıkarıldı.
- 11.045.085 kararlık açık veri seti indirildi ve her dosyası özetiyle doğrulandı. Setten 20 karar resmi metinle karşılaştırıldı: 20'sinin de metni aynıydı.
- Kanun listesi alındı (917 kanun). Beş temel kanunun 2.851 maddesi ayrıştırıldı; 15 madde ayrı bir kaynaktaki metinle karşılaştırıldı, içerik farkı çıkmadı.

### 19-21 Aralık: çalışır hale getirme
- Testler geçiyordu ama sunucu hiçbir uygulamaya kayıtlı değildi; yani kullanıcı için çalışmıyordu. Claude Code ve Claude Desktop'a kaydedildi, belgelerdeki her komut yazıldığı gibi çalıştırılıp düzeltildi.
- KHK ve Cumhurbaşkanlığı Kararnameleri eklendi.
- Teyit ölçüldü: 20 gerçek alıntının 20'si doğrulandı, bozulan 5 alıntının 5'i reddedildi, 5 uydurma künyenin 5'ine "belirsiz" dendi.
- Bu ölçüm gerçek bir kusur çıkardı: resmi site tarihi saat dilimi farkıyla veriyordu, sistem her kararı bir gün erken gösteriyordu. Düzeltildi.
- Olay anlatımıyla arama eklendi. İlk ölçüm şartı geçmedi; yöntem değiştirildi, yeni olaylarla yapılan ölçüm geçti.

### 22 Aralık: arama kalitesi
- 11 milyon kararın tamamı için kelime dizini kuruldu (17 dakika). Daire bilinmese de olayın yoğunlaştığı daireler bulunur oldu.
- Dört yerel dil modeli aynı koşullarda, tek tek karşılaştırıldı. Kabul şartını yalnız BİLGE geçti ve ikinci sıralayıcı olarak eklendi.
- 177 karar resmi siteden çekilip denetlendi: 177'si de gerçekti.
- 52 karar, hangi yöntemin bulduğu gizlenerek avukat tarafından puanlandı.
- Daire ve tarih de artık resmi metnin kendisinden denetleniyor.
- Aynı aramaya resmi sitedeki yeni kararlar eklendi. Üç kabul şartından ikisi geçilemedi; bu kol destek olarak duruyor ve sınırı açıkça yazılıyor.

### 23 Aralık: yayın ve kanıt
- 0.1.0 ve 0.1.1 yayımlandı.
- 0.2.0 ile sohbetteki model hem kararı hem kanun maddesini resmi metne karşı sınayıp sonucu avukata kanıtıyla sunuyor. Ayrıntı 5. bölümdedir.
- Teyit kuralları yanlış onay aranarak denetlendi. Yarım sözcükle biten alıntıya, başka mahkemenin aynı numaralı kararına, okunamayan metne ve iptal edilmiş hükme "doğru" denebildiği durumlar bulundu; her biri önce teste, sonra koda işlendi.
- **Olaydan maddeye** yolu eklendi: bulunan kararların andığı maddeler sayılır, resmi madde metinleriyle birlikte sıralanır, metin ve olay tarihindeki durumla önerilir.
- Arama hızlandırıldı: karar metinleri hızlı okunan ikinci bir kopyadan alınıyor, dairelerin aramaları aynı anda yapılıyor. Aday seçimi her dairenin kendi kelime ağırlığıyla yapılır oldu.
- Resmi sitenin 6 saniyelik istek aralığı cevabı bekletiyordu. Aralık değiştirilmedi; cevap en çok 30 saniye dolayında dönüyor, yeni kararların kalanı arka planda okunuyor ve aynı arama tekrarlanınca geliyor. Arka plan, başka bir araç çalışırken siteye gitmez.
- Bilgisayarın üç işlem birimi de denendi. İki model grafik biriminde çalışıyor; işlemcide çalışan parça en az iki çekirdeği boş bırakıyor; büyük model bellekte 5 GB boş yer yoksa açılmıyor.
- Gerçek sunucuyla farklı hukuk dallarından olaylar denendi ve testlerin görmediği kusurlar çıktı: kanun kısaltması tanınmıyordu, Kat Mülkiyeti Kanunu'nun yayım tarihi resmi sayfadaki yazım hatası yüzünden okunmuyordu, aynı numarayı taşıyan iki kanundan yanlışının adı gösterilebiliyordu, metni yerelde olmayan kanun boş dönüyordu, resmi katalogda bulunmayan değişiklik kanunları asıl kanunun önüne geçebiliyordu. Hepsi düzeltildi.

### 24 Aralık: temel kanunlar ve yürürlükten kalkmış kanunlar (0.2.1)
- Listedeki 205 temel kanunun kalan metinleri 30 saniye arayla alındı (107 metin). Site uyarı vermedi.
- İnen metinler denetlenince bir kusur çıktı. Yürürlükten kalkmış kanunların resmi belgesi önce maddelerin eski hallerini, sonra kanunun kendisini yazıyor; sistem ikisini karıştırıyordu. Eski Medeni Kanun'un (743) asıl metni ekler bölümü sanıldığı için maddeleri bulunamıyor ya da belirsiz dönüyordu; eski Sosyal Sigortalar Kanunu'nda (506) 53, eski İş Kanunu'nda (1475) 33 madde birden çok kez görünüyordu. Düzeltildi: üç kanunda da her madde bir kez görünüyor, eski hali ayrıca duruyor.
- Avukatın dilekçede kullandığı yazımlar denendi. "818 sayılı Borçlar Kanunu" ve "765 sayılı TCK" belirsiz, "556 sayılı KHK" bulunamadı dönüyordu; artık metin geliyor ve yürürlükten kalktığı yazılıyor.
- Kurulum belgesi yürürlükten kalkmış kanunların listesini almıyordu; komuta eklendi.

### 24 Aralık, akşam: yapay zeka bilmeyen hukukçu da kurabilsin (0.3.0)
- **İstek:** programı bilgisayardan anlamayan bir hukukçu da kurabilsin; "tek tık" ya da "tek cümle" yetsin.
- **Çözüm:** Claude Desktop için tek dosyalık uzantı; karar arşivi için sohbete yazılan tek cümle. İndirme, dizinler, küçük model ve temel kanunlar arka planda sırayla kurulur, yarıda kalırsa kaldığı adımdan sürer. Anlatım [`HUKUKCULAR-ICIN.md`](https://github.com/bcancapar-spec/cancapar/blob/main/HUKUKCULAR-ICIN.md) dosyasındadır.
- **Boş bir kullanıcı klasöründe baştan kurunca çıkan eksikler:** arşiv kararlarını resmi siteye bağlayan karşılaştırma kaydı yalnız geliştirme bilgisayarındaydı; kanun listesi ve temel kanunlar ayrı komut istiyordu; program, pakette olmayan komutlara yönlendiriyordu; arka plandaki kurulum Claude kapanınca kapanıyordu. Hepsi giderildi.
- **Kesinti denemesi:** kurulum süreci indirmenin ortasında zorla kapatıldı. Program yeniden açılınca biten adımları atladı ve dosyayı kaldığı bayttan sürdürdü. Yayından önce yapılan ayrı bir kod incelemesi sekiz eksik daha buldu (internet kesilince kendiliğinden sürmeme, içeriği bozuk kalan dosyada takılma, yarım dosya yüzünden yanlış "disk dolu" uyarısı gibi); hepsi testiyle birlikte giderildi.
- **Süre:** geliştirme bilgisayarında (16 çekirdek, 32 GB bellek) indirmeden sonraki hazırlık 25 dakika sürdü. Kanun metinleri resmi siteden 10 saniye arayla alınır; 209 metin yaklaşık 35 dakika eder.

### 25 Aralık: tek bağlantıyla aynı sistem (0.4.0)
- **İstek:** tek bağlantıdan giren herkes geliştiricinin kullandığı sistemin aynısını kurabilsin.
- **Eksik olan:** ikinci sıralama modeli (BİLGE) elle ve ayrı bir ortamda çevrilerek kuruluyordu. TÜBİTAK'ın lisansı çevrilmiş halin dağıtımına izin verdiği için dosyalar lisans metniyle birlikte [`Cancapar/cancapar`](https://huggingface.co/Cancapar/cancapar) deposuna kondu ve kurulumun sekizinci adımı oldu.
- **Donanım farkı:** BİLGE yalnız Intel grafik biriminde çalışır; olmayan bilgisayara inmez. Katkısı 48 olaylık ölçümde 26'dan 29'a çıkmasıdır; onsuz da arama çalışır.
- **Örnek soru:** doğal dille yazılmış bir olay (üst kattan su sızması) sayfaların başına, uzantı tanıtımına ve sunucunun hazır sorusuna (`ornek_olay`) kondu. Üç deneme anlatımından en isabetli sonucu veren seçildi.

### 26 Aralık: anlam dizini, eğitilmiş küçük model, yönetmelikler (0.5.0)
- **İstek:** kararlar yalnız kelimeyle değil anlamla da bulunsun; yeni tarihli Yargıtay ve Danıştay kararları öne alınsın; yönetmelik ve genelgelere de erişilsin; bulunan kararın dayandığı mevzuat bugün hala geçerli mi, sistem söylesin.
- **Eğitilmiş küçük model:** çok dilli küçük model, yalnız herkese açık karar arşiviyle Türk hukukuna uyarlandı. Avukatın kendi dosyaları eğitimde kullanılmadı. Ayrıntı [model sayfasındadır](https://huggingface.co/Cancapar/cancapar/blob/main/e5-hukuk/README.md).
- **Anlam dizini:** gerekçesi olan 5.798.422 kararın vektörü çıkarıldı; bu iş geliştirme bilgisayarında yaklaşık 19 saat sürdü. Kuran kişi beklemez, hazır dizin iner (2,7 GB). Dizinde karar metni yoktur.
- **Aday seçimi ve sıralama:** kelimeyle ve anlamla bulunanlar tek sırada birleşiyor; son sırada iki modelin puanı birlikte sayılıyor.
- **Mevzuat uyarısı:** kararın dayandığı esasa ilişkin madde sonradan değişmiş ya da kanun kalkmışsa sonuçta yazılıyor. Uyarı kararı elemez ve geriye atmaz; emin olunamayan yerde "belirlenemedi" denir.
- **Güncel karar tercihi:** yakınlığı benzer kararlardan yeni olan öne alınıyor. Olay on yıldan eskiyse uygulanmıyor.
- **Yönetmelik, tebliğ, genelge:** adıyla ya da resmi site bağlantısıyla isteniyor, metin resmi siteden alınıyor. Kurum yönetmelikleri (4.048) ve genelgelerin (29) ad listesi pakettedir. Tebliğ adları alınırken site 429 verdi; iş o anda durduruldu ve yeniden denenmedi. 5.011 tebliğin 1.660'ının adı alınabilmişti; eksik liste pakete konmadı, sorulan tebliğ sitede aranıyor.
- **Ofis modeli denendi, alınmadı:** avukatın kendi dilekçelerinden öğrenen ayrı bir düzen yalnız onun bilgisayarında denendi. Kazanç, aynı kararın birden çok dosyada geçmesinden kaynaklanıyordu; bu sorular ayrılınca kazanç kalmadı.

### 26 Aralık, öğleden sonra: ChatGPT, Antigravity ve Gemini CLI (0.6.0)
- **İstek:** kurulum yalnız Claude'da değil, ChatGPT'de ve Google Antigravity'de de tek cümleyle yapılabilsin.
- **Çözüm:** her uygulama için aynı cümle. Kurulumu yapan yapay zeka programı kurar, sonra tek komutla içinde çalıştığı uygulamaya tanıtır. Komut ayar dosyasında yazılı olanı değiştirmez, önce yedek alır, sunucuyu açıp dener.
- **Denemede çıkan iki sorun:** Codex, uygulama açıldıktan sonraki ilk mesajda sunucuyu yalnız 1 saniye bekliyordu; bu sunucu 2,3 saniyede açıldığı için ilk mesajda araç görünmüyordu. Uzun arama sonucunu da ortasından kesiyordu; aradaki kararlar kayboluyordu. İkisi de tanıtma kaydındaki ayarla giderildi ve aynı deneme yinelenerek görüldü.
- **Elenen yol:** sunucuyu "zorunlu" yapmak ilk sorunu çözüyor, ama sunucu bozulursa uygulamada hiçbir sohbet açılmıyor.
- **Ne denendi:** Codex 0.180.0 ile arama ve madde getirme; Gemini CLI 0.74.1 ile bağlantı; Antigravity'nin 1.6.4 sürümlü kendi programıyla kaydın okunması. ChatGPT ve Antigravity pencerelerinde, bir kullanıcının hesabıyla baştan sona deneme yapılmadı.
- **Genelge sayısıyla arama:** "2026/9 sayılı genelge" boş dönüyordu, çünkü sitenin listesinde yalnız sıra sayısı var, yıl yok. Artık kayıt sayıyla bulunur, yıl metnin başındaki sayıdan sınanır. Başka yılın genelgesi sonuç diye verilmez.

### 27-28 Aralık: teyit dili, son 8 yıl, denetim düzeltmeleri (0.7.0)
- **Teyit dili:** bir atfın kesin teyit edilip edilmediği artık ayrı alanda (`kesin_teyit`) yazılıyor; edilmediyse nedeni de söyleniyor (`teyit_engelleri`). Kanıtın ilk satırı da aynı şeyi söyler.
- **Yarım alıntı:** cümle bitmeden kesilen alıntı "doğrulandı" diye geçmiyor; cümlenin devamı gösteriliyor. "Kabul" sözünden sonra "edilemez" geliyor olabilir.
- **Daire:** karar yalnız numarasıyla bulunduysa "dairesi sınanmadı" denir; aynı numarayı başka dairenin kararı da taşıyabilir.
- **Mevzuat:** bütünüyle yürürlükten kalkmış mevzuat, geçici madde ve olay tarihi verilmeden sınanan değişmiş madde ayrı ayrı uyarılıyor.
- **Son 8 yıl:** avukatın kuralıyla son 8 yılın kararları öne alınıyor, liste en yeniden eskiye diziliyor. Olaya en yakın karar ayrı bir sırayla (`ilgi_sirasi`) gösteriliyor. Daha eski karar çıkarsa kaç tane olduğu yazılıyor.
- **Arşivin sınırı:** bilgisayardaki arşivin hangi aydan sonra eksik olduğu cevapta yazılıyor; boş sonuç, kararın yokluğu gibi sunulmuyor.
- **İndirilen dosyalar:** model ve verilerin tam sürümü, özeti ve lisansı tek listede (`tedarik.json`); inen dosya bu özete göre denetleniyor.
- **Bilinen sınır:** üst mahkemenin bozduğu bir istinaf kararı ayrıca işaretlenmez, aynı metnin birden çok künyeyle yayımlandığı istinaf kararları ayıklanmaz. Yönetmelik ve tebliğde maddenin olay tarihindeki hali çoğu kez "belirsiz" döner. İstinaf kararına dayanmadan önce resmi kaynaktan doğrulayın.

## 5. Kanıt nasıl çalışır

Sohbetteki model bir kararı ya da maddeyi kullanmadan önce sınar. Kararda `ictihat_dogrula`, maddede `mevzuat_getir` (alıntı ve gerekirse olay tarihiyle) çağrılır. Cevaptaki `kanit` alanı avukata olduğu gibi gösterilebilir. Gerçek bir örnek:

```
KANIT: BELİRSİZ
Karar: Ankara 1. Asliye Ticaret Mahkemesi, E. 2023/486, K. 2024/15, T. 15.01.2024
Künye: doğrulanamadı (uyan: daire, esas no, karar no)
Dikkat: Resmi sayfadaki metnin başında başka numara yazıyor (2023/510, 2024/72); metin başka bir karara ait olabilir. Kararı mahkemesinden ya da UYAP'tan teyit edin.
Resmi sayfa: https://mevzuat.adalet.gov.tr/ictihat/1003887700
```

Burada kayıt doğru görünüyor, ama resmi sayfada başka numaralı bir metin duruyor. Sistem ne "doğru" ne "yanlış" der; ne gördüğünü yazar.

Kanunlarda ayrıca şunlar denetlenir: alıntı o maddede mi, başka maddede mi geçiyor; madde sonradan değişmiş mi; olay tarihinde bu metin yürürlükte miydi; alıntı maddenin eski metninden mi geliyor. Örnek: TBK m.344 2019'da değişti. 2018 tarihli bir olay için sistem bugünkü metni "aynısı" diye sunmaz, `DEGISMIS` der.

Kanıtın sınırı da kanıtta yazılıdır: metnin varlığı gösterilir, kararın sizin iddianızı desteklediği gösterilmez. Kararı okumak avukatın işidir.

## 6. Ölçümler

Şartlar ölçümden önce yazıldı. Geçilemeyenler çıkarılmadı.

| Ne ölçüldü | Sonuç | Şart |
|---|---|---|
| Bozulan ya da uydurulan künye ve alıntılar (21 Aralık, 10 deneme) | Hiçbirine "doğru" denmedi | geçti |
| 98 kanun metninde alıntı sınaması (23 Aralık) | 3.000 doğru alıntının hepsi bulundu; bozulan 3.000, sayısı değiştirilen 846 ve başka maddeye yazılan 2.922 alıntının hepsi yakalandı | geçti |
| 212 kanun metninde alıntı sınaması (24 Aralık) | 6.241 doğru alıntının hepsi bulundu; bozulan 6.241, sayısı değiştirilen 1.640 ve başka maddeye yazılan 6.057 alıntının hepsi yakalandı | geçti |
| Bilinen kanun değişikliklerinin tarihi (52 deneme) | 48'i beklendiği gibi. Kalan 4'ün ikisinde beklentinin kendisi yanlıştı, ikisinde sistem temkinli cevap verdi | |
| Olay aramasında kaynak kararın ilk 10'a girmesi (48 olay, daire ve yıl verilmiş) | Küçük modelle 26, BİLGE ile 29 | geçti |
| Olay araması, ilk yöntem (12 olay) | Kaynak karar 5 olayda ilk 10'da (şart 6) | **geçmedi**, yöntem değişti |
| Olay araması, değişen yöntem (12 yeni olay) | Kaynak karar 9 olayda ilk 10'da, 10 olayda ilk 25'te (şart 7) | geçti |
| Olay araması, daire verilmeden (12 olay) | Dört şarttan üçü sağlandı; doğrudan emsal oranı %58 (şart %60) | **geçmedi** |
| Yeni aday seçimi, daire verilmeden, yöntemin seçildiği 36 olay | Kaynak karar ilk 10'da 9 iken 14 | geçti |
| Yeni aday seçimi, ayrı tutulan 12 olay | İlk 10'da 6 iken yine 6; düşmedi, artmadı | geçti |
| Hız, 24 olay, uygulamanın başlattığı komutla | Ortalama 37,8 saniyeden 24,9'a; en uzun 56,0'dan 52,5'e | geçti |
| Resmi site de aranırken ilk cevap (5 olay) | 30-43 saniye, önce 50-60; arka plandaki okuma bittikten sonra tekrarı 2-4 saniye | |
| 0.5.0, daire verilmeden, yayımlanan 72 olay, programın kendi komutuyla | Kaynak karar ilk sırada 11, ilk 10'da 22, ilk 25'te 28 olayda; 0.4.0'ın yöntemiyle 9, 23 ve 27 | |
| 0.5.0, gerçek dilekçelerde dayanılan 294 karar, yalnız metin verilerek | İlk 5'te 13 iken 24, ilk 10'da 22 iken 37, ilk 25'te 37 iken 51; ilk sırada 3 iken 2 | |
| 0.5.0, gerçek dosyalardan 61 soru | İlk 10'da 3 iken 4, ilk 25'te 5 iken 8 | |
| 0.5.0, arama süresi (72 olay) | Ortalama 18,9 saniye, en uzun 30,3 | |
| Uygulanacak madde ilk 5'te, yöntemin seçildiği 48 olay | 38 | |
| Uygulanacak madde ilk 5'te, ayrı tutulan 24 olay | 21 | |
| Resmi siteden yeni karar kolu (24 olay) | En yakın üç yeni karardan biri 6 olayda geldi (şart 18) | **geçmedi** |
| Avukat puanı, 8 olayın ilk 3 kararı (24 karar) | 11 doğrudan emsal, 9 kısmen ilgili, 4 ilgisiz | |

0.5.0'ın kazancı dilekçe metniyle aramadadır. Yayımlanan 72 olayda ilk 10 değişmedi: eski yöntemin ayarlandığı 48 olayda 19'dan 15'e indi, kalan 24 olayda 4'ten 7'ye çıktı. Ayar bu sorulara bakılarak seçildi, ayrı tutulan bir sınama kümesi yoktur. Eski yöntemin sayıları aynı modellerle yapılan benzetimdir. Madde önerisi 0.5.0 ile yeniden ölçülmedi.

23 Aralık'taki aday seçiminin kazancı da her yerde aynı değildi: 24 olayın ilk yarısında kaynak kararı ilk 10'a giren olay 2'den 6'ya çıktı, ikinci yarısında 3'ten 2'ye indi. Uygulanacak madde anahtarını yapay zeka hazırladı; avukat denetiminden geçmedi.

Avukat puanlaması küçük bir örnektir ve tek avukatın değerlendirmesidir. Yapay zekaya yaptırılan puanlama avukatınkiyle ancak yarı yarıya örtüştü; bu yüzden kalite kararı yalnız yapay zeka puanına dayandırılmadı.

## 7. Yanlış çıkanlar ve ne öğretti

- **"Testler geçti" yetmedi.** Sunucu hiçbir uygulamada açılmıyordu. O günden sonra ölçüt gerçek kullanım oldu.
- **Bir günlük tarih kayması.** Doğru tarihe "hatalı", bir gün önceki yanlış tarihe "doğrulandı" deniyordu. Gerçek kararlarla yapılan ölçüm olmasa görülmeyecekti.
- **Değişen maddeye "değişmedi" denmesi.** TBK m.344'ün 2019 değişikliği yalnız dipnotta yazıyordu ve gözden kaçıyordu. Şimdi dipnotlar ve kanun sonundaki yürürlük tabloları da okunuyor.
- **Dipnot tek başına yanıltabiliyor.** TBK m.344'ün dipnotu "bu madde 8 yıl süreyle uygulanmaz" der; asıl hüküm yalnız tacirlerin ve tüzel kişilerin işyeri kiralarını kapsar ve kanunun sonunda yazılıdır. Kanıt artık ikisini birlikte gösteriyor.
- **6 saniye her zaman yetmiyor.** 19 Aralık'ta uzun bir çekimin yaklaşık 50. isteğinde site 429 verdi. Toplu işlerde aralık bu yüzden uzatıldı.
- **Her duruş siteden değildir.** 23 Aralık gecesi temel kanunlar alınırken araç durdu ve kayda "site 429 verdi" yazıldı. Yanlıştı: site uyarı vermemişti; aynı anda arama yapılınca araç kendi bekleme sınırına takılmıştı. Araç şimdi sırasını bekliyor ve duruşun kimden geldiğini ayrı yazıyor.
- **Daha küçük model daha hızlı olmadı.** BİLGE'nin 4 bite indirilmesi belirgin bir kazanç vermedi; süreyi okunan metnin uzunluğu belirliyor.
- **Yapay zeka çipi hız kazandırmadı.** Küçük model bu birimde parça başına 52, grafik biriminde 11-14 milisaniye sürdü. Kullanılmadı.
- **Düşük öncelikle çalıştırmak bilgisayarı korumadı, aramayı kilitledi.** Dört denemenin üçü 38 saniyede bitmedi. Yerine boş çekirdek bırakmak seçildi.
- **Eğitim verisi olaya benzemeyince model kötüleşti.** Küçük model arşivden 5.047 çiftle uyarlandı; ayrılmış çiftlerde iyileşti, gerçek olay anlatımlarında ilk 10 isabeti 8'den 5'e indi. Açılmadı.
- **Madde önerisinde büyük modelin sırası işe yaramadı.** "Olaya en yakın kararların andığı madde daha ağır basmalı" düşüncesi 13 kuralla denendi; hiçbiri doğru maddeyi ilk 5'e daha çok getirmedi. Sade kural kaldı.
- **Tek soruyla yöntem seçilmez.** İlk arama ölçütü tek bir kira sorusuydu ve yöntemleri ayırt edemiyordu. Olay seti bu yüzden kuruldu ve ayrıca yayımlandı.

- **"Kurulum belgesi var" yetmedi.** 0.2 sürümlerinin belgesi izlenince arşiv kararları resmi bağlantı taşımıyordu; geliştirme bilgisayarında her şey hazır durduğu için görülmedi. Kurulum artık boş bir klasörde, kullanıcının izleyeceği yoldan deneniyor.

- **Aynı anda iki arama birbirinin satırını alabiliyordu.** 0.2.1 ve öncesinde karar arşivinin künye dizini kilitsiz okunuyordu. Aynı anda iki istek gelirse arama hata verebiliyor, seyrek olarak bir isteğe ötekinin karar satırı dönebiliyordu. Yük altında düşen bir test araştırılınca bulundu; 0.3.0'da okuma tek sıraya alındı ve bunu sınayan test eklendi. Teyit aracı bu dizinden yalnız adayı alır ve sonucu resmi metinle ayrıca karşılaştırır; bozuk bir aday teyidin çıkmamasına yol açabilirdi.

- **Tahmin ölçümün yerini tutmadı.** Anlam dizini kurulmadan önce, 294 dilekçe sorusunda aranan kararın 95 kez aday olacağı hesaplanmıştı. Dizin bitince aynı yöntemle 59 çıktı. Tahmin rastgele seçilmiş 16.000 karardan bütün arşive genişletilmişti ve iyimserdi. Aday seçimi bunun üzerine yeniden kuruldu.

- **Ölçü kullanım biçimine uymalıdır.** Yeni sıralama önce yalnız olay metniyle ölçüldü ve iyi göründü. Gerçek kullanımda sohbetteki model hukuki terimleri de verir; aynı olaylar terimleriyle ölçülünce doğru kararın ilk sırada çıkması 9'dan 7'ye düşüyordu. Ayar yayından önce iki kullanımda birden ölçülerek değiştirildi.

## 8. Bilinen eksikler

- Arşiv 2026'nın bir bölümünü içermiyor; yeni kararlar yalnız resmi siteden, sınırlı sayıda gelir.
- 205 temel kanunun metni pakette yoktur; arşiv kurulumunun son adımı bunları resmi siteden 10 saniye arayla alır. Arşivsiz kurulumda her kanun ilk gerektiğinde kendiliğinden gelir.
- Madde önerisi bulunan kararlara dayanır. Yeni çıkan kanunun maddesi, ona dayanan karar az olduğu için geride kalabilir.
- Aranan karar bazı olaylarda aday listesine hiç girmiyor (0.5.0'da, daire verilmeyen 72 olayın 32'si). Sıralama ne kadar iyi olursa olsun bu kararlar bulunamaz.
- Maddelerin eski metni çoğu değişiklikte resmi belgede yer almıyor. Bu durumda sistem eski metni uydurmaz, bulunamadığını yazar.
- "Ek Geçici Madde" başlıklı maddeler tek tek getirilemiyor (en çok 5434 ve eski 506 sayılı Kanunda). Başka maddeye karıştırılmıyor, metin uyarı taşıyor.
- Eski kanunla aynı numarayı bugün başka bir metin taşıyorsa önce o gelir; eski kanunun kaydı notta yazar. Örnek: 6570 bugün İstanbul Tahkim Merkezi Kanunu'dur, eski kira kanunu "Mülga 6570" yazılarak istenir.
- Yönetmelik, tebliğ ve genelge istenince resmi siteden alınır; tebliğ adlarının yerel listesi eksiktir (5.011 tebliğin 1.660'ı).
- Sistem yalnız Windows 11'de ve tek bilgisayarda denendi. Yeni kurulum aynı bilgisayarda, boş bir kullanıcı klasöründe ve Claude Desktop'ın kullandığı komutla denendi; uzantı Claude Desktop penceresinden başka bir bilgisayara henüz kurulmadı. ChatGPT ve Antigravity pencerelerinden de henüz kurulmadı.

## 9. Sırada ne var

Gerçek dosyalarda deneme, 2026 kararlarının arşive eklenmesi ve ikinci bilgisayara kurulum. Toplu çekim resmi siteye yük bindirdiği için ayrıca karara bağlanacaktır.

## 10. Bu belgede olmayanlar

Günlük çalışma notları olduğu gibi yayımlanmadı; kişisel klasör yolları ve oturum ayrıntıları içeriyor. Kararların, ölçümlerin ve yanlışların özeti bu belgededir. Karar metinleri, dizinler ve model dosyaları da depoda yoktur; nereden alınacakları kurulum belgesindedir.
