# hukuk-mcp

Avukatın kendi bilgisayarında çalışan Türk hukuku araştırma sunucusu (MCP). Olayı kendi cümlelerinizle anlatırsınız; sistem 11 milyon kararlık yerel arşivde yakın kararları bulur. Dilekçeye girecek künyeyi ve alıntıyı resmi metinden teyit eder.

**Hazırlayan: Av. Bayram Can Çapar.** © 2026, MIT lisansı.

Sürüm 0.1.1. Windows 11'de geliştirildi ve denendi.

> Resmi bir kurumla bağlantısı yoktur ve hukuki tavsiye vermez. Bulunan karar **adaydır**; dilekçeye yalnız `ictihat_dogrula` ile teyit edilen ve sizin okuduğunuz karar girmelidir.

## Ne yapar
- **Olaydan karar arama.** Anahtar kelime yerine olay anlatımı. Daire bilinmiyorsa olayın yoğunlaştığı daireleri kendisi bulur.
- **Teyit.** Künye (daire, esas, karar, tarih) ve alıntı resmi metinle karşılaştırılır. Belirsiz durumda "doğru" demez; `BELIRSIZ` ya da `KISMI` döner.
- **Yeni kararlar.** Arşivde olmayan yeni kararlar aynı aramada resmi siteden de aranır.
- **Mevzuat.** Kanun, KHK ve Cumhurbaşkanlığı Kararnamesi maddeleri fıkra ve bent düzeyinde, yürürlük bilgisiyle gelir.
- **Resmi bağlantı.** Bedesten kimliği taşıyan her kararın yanında `mevzuat.adalet.gov.tr` adresi bulunur.

## Nasıl çalışır
1. Olaydan çıkan hukuki terimlerle yerel kelime dizininde en çok 180 aday bulunur.
2. Adaylar küçük bir modelle (E5) anlatıma yakınlığa göre sıralanır.
3. Öne çıkan 40 karar daha büyük Türkçe modelle (BİLGE) yeniden sıralanır. Bu adım isteğe bağlıdır ve Intel grafik birimi ister.
4. Sohbetteki model kararları okur, ilgisizleri eler; dilekçeye girecek olanlar resmi metinle teyit edilir.

## Araçlar (11)
| Konu | Araçlar |
|---|---|
| İçtihat | `ictihat_ara`, `ictihat_ara_coklu`, `ictihat_getir`, `ictihat_icinde_ara`, `ictihat_dogrula`, `ictihat_onbellekte_ara` |
| Mevzuat | `mevzuat_ara`, `mevzuat_getir`, `mevzuat_durum` |
| Genel | `teyit_defteri`, `kaynak_durumu` |

Araçların tam sözleşmesi: [`docs/arac-sozlesmesi.json`](docs/arac-sozlesmesi.json).

## Kurulum
Adımlar [`KURULUM.md`](KURULUM.md) dosyasındadır. Karar arşivi ve modeller depoda yoktur; kaynaklarından ayrıca indirilir. Bütün parçalarla yaklaşık 20 GB disk gerekir. BİLGE'nin çevrilmesi sırasında geçici olarak daha fazlası kullanılır.

## Gizlilik
- Olay anlatımı resmi siteye gönderilmez; yalnız hukuki terimler gider. T.C. kimlik numarası, e-posta, telefon veya IBAN içeren sorgu hiç gönderilmez.
- Sorgular günlüğe yazılmaz. Teyit defteri alıntının metnini değil, yalnız özetini (SHA-256) tutar.
- **Sohbet uygulamanız ayrıdır.** Yazdığınız metin ve araç sonuçları, kullandığınız sohbet uygulamasının (örneğin Claude) sağlayıcısına gider. Müvekkil adı ve dosya numarası yazmayın.

## Resmi siteye karşı kurallar
İstekler 6 saniye arayla yapılır. Site 429 ya da 403 verirse veya doğrulama sayfası gösterirse sistem durur ve bunu söyler. Engel aşılmaya çalışılmaz; vekil sunucu ve tarayıcı taklidi yoktur.

## Ölçümler
48 olay kullanıldı. Her anlatım, gerçek bir kararın olay bölümünden günlük dille yazıldı; aranan, o kararın kendisidir. Set ayrıca yayımlandı: [`Cancapar/turk-hukuku-olay-arama-seti`](https://huggingface.co/datasets/Cancapar/turk-hukuku-olay-arama-seti) (CC BY 4.0).

| Ölçüm | Sonuç |
|---|---|
| Aranan karar ilk 10'da, yalnız küçük model | 48 olayın 26'sı |
| Aranan karar ilk 10'da, BİLGE ile | 48 olayın 29'u |
| Ortalama arama süresi (24 olay, daire verilmeden) | 20,6 saniye |
| İlk arama (modeller açılırken, iki deneme) | 32 ve 47 saniye |

Süreler Intel Core Ultra 7 255H işlemcili, 32 GB bellekli bir dizüstünde ölçüldü.

Bir avukat 8 olayda ilk 3 kararı puanladı: 24 kararın 11'i doğrudan emsal, 9'u kısmen ilgili, 4'ü ilgisizdi. Örnek küçüktür; başka olaylarda sonuç farklı olabilir.

Önceden yazılan bazı şartlar geçilemedi. Ayrıntı `docs/olay-olcum-1.json`, `docs/olay-olcum-3.json` ve `docs/bedesten-ilgi-1.json` dosyalarındadır.

## Bilinen sınırlar
- Arşivde Danıştay kararları Mart 2025'e, Yargıtay kararları Ocak 2026'ya, istinaf ve ilk derece kararları Mayıs 2026'ya kadardır. Sonrası yalnız resmi siteden, sınırlı sayıda gelir.
- Mevzuatta yalnız bugünkü metin vardır; eski tarihli metin verilmez. Yalnız dipnotta yazılı değişiklikler değişiklik zincirinde görünmez (örnek: TBK m.344).
- "Karar bulunamadı" kararın olmadığını göstermez.
- Testler yalnız Windows ve Python 3.14 ile çalıştırıldı.

## Emek ve atıf
Bu çalışma Av. Bayram Can Çapar'ın eseridir. Sunucunun başarılı her cevabı `yapimci` alanında şu satırı taşır ve sohbetteki modelden bunu cevabın sonunda bir kez göstermesi istenir:

```
hukuk-mcp © 2026 Bayram Can Çapar (MIT), https://github.com/bcancapar-spec/hukuk-mcp
```

Satır dilekçe metnine yazılmaz. Atıf bilgisi [`CITATION.cff`](CITATION.cff), yapay zeka araçlarına not [`AGENTS.md`](AGENTS.md) dosyasındadır.

## Lisans ve kaynaklar
- Kod: MIT ([`LICENSE`](LICENSE)). Üçüncü taraf bildirimi: [`NOTICE`](NOTICE).
- Karar arşivi: [`mrfg/turkish-court-decisions`](https://huggingface.co/datasets/mrfg/turkish-court-decisions) (CC0). Bu depoda dağıtılmaz.
- Küçük model: [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small) (MIT).
- **Built with Bilge** (Bilge ile geliştirilmiştir): [`BILGEM-AI/Bilge-embedding-1B`](https://huggingface.co/BILGEM-AI/Bilge-embedding-1B), lisans https://bilge.gov.tr/license. Model bu depoda dağıtılmaz. TÜBİTAK bu projeyi hazırlamamış, denetlememiş ve onaylamamıştır.

Kod içindeki "TASARIM" atıfları yayımlanmayan iç tasarım belgesinedir.
