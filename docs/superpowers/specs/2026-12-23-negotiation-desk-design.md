# Negotiation Desk: Tasarım

**Tarih:** 2026-12-23
**Durum:** Onaylandı (2026-12-23)
**Geçici ad:** `negotiation-desk`

## 1. Ne yapıyoruz, neden?

Şirket adına satın alma pazarlığı yapan bir ajan sistemi. Kullanıcı "200 laptop lazım, en fazla 200.000 €, 3 hafta içinde teslim" yazar. Sistem birkaç tedarikçiyle aynı anda pazarlık eder, teklifleri karşılaştırır ve kullanıcının onayını aldıktan sonra sipariş verir.

**Amaç:** GitHub'da LangChain, LangGraph ve LangSmith'in yerinde kullanıldığını gösteren, mimarisi ciddi bir portfolyo projesi.

**Neden çok ajanlı?** Tarafların birbirinden sakladığı bilgi var. Her şeyi bilen tek bir ajan olsaydı pazarlık olmazdı.

### Hedefler
- Paralel, turlu, yarıda kalınca devam eden ve insan onayı bekleyen gerçek bir LangGraph akışı
- Kritik kuralların prompt'la değil kodla uygulanması
- Tekrarlanabilir ölçüm: ajan, basit kurallı bottan iyi mi, ne kadar?

### Kapsam dışı
- Gerçek tedarikçi, e-posta, ödeme ya da ERP bağlantısı
- Çok kullanıcılı kullanım ve oturum açma
- Fine-tuning

### Olursa başarısız sayacağımız şeyler
- LangGraph'ın süs kalması, yani işin düz bir `for` döngüsüyle de aynı şekilde yapılabilmesi
- Ajan kazansın diye simülatörü ya da testleri eğip bükmek
- Yalnızca bir demo senaryosunda çalışması

## 2. Kullanıcı ne görür?

```
$ desk run "200 laptop, en fazla 200.000 €, 3 hafta içinde. Garanti önemli."

Tur 1   Nordic   1.040 €  15 gün  24 ay garanti
        Atlas      910 €  35 gün  12 ay garanti
        Vertex   1.090 €   7 gün  36 ay garanti
...
Tur 4   Nordic     955 €  15 gün  36 ay garanti   ← öneri

Neden Nordic: Atlas daha ucuz ama 3 haftaya yetişmiyor.
Onay bekliyor: desk approve run-7f3a   |   desk reject run-7f3a --reason "..."
```

Tutarlar temsilidir. `desk resume <run>` yarıda kalan işi sürdürür, `desk eval` ölçümü çalıştırır. Ret gerekçesi yeni bir pazarlık turunun girdisi olur. Her ret en fazla 2 ek tur açar. Bir çalıştırmada en fazla 2 kez reddedilebilir, üçüncü ret işi anlaşmasız kapatır.

## 3. Yaklaşımlar

| Yaklaşım | Artısı | Eksisi |
|---|---|---|
| **A. Tur tur ilerleyen ortak graph** (seçilen) | Her turdan sonra teklifler karşılaştırılır, birinin teklifi diğerine karşı kullanılır | Yavaş tedarikçi o turu bekletir |
| B. Her pazarlık baştan sona ayrı yürür, en sonda karşılaştırılır | Daha basit | Tedarikçiler arasında rekabet doğmaz, pazarlığın en güçlü kozu kaybolur |
| C. Tedarikçileri araç gibi çağıran tek ajan | En az kod | Tur sırası, limit ve paralellik modele kalır, denetimi zordur |

Kullanıcı, yeni tura dönen ortak akışı ve şirket satın alması senaryosunu onayladı. Yavaş tedarikçi sorununu tur başına zaman aşımıyla çözüyoruz.

## 4. Mimari

![Mimari diyagram](../../assets/architecture-light.svg)

```
intake ──(eksik bilgi)──> kullanıcıya sor ──> intake
   │
   v
teklif iste ──(tedarikçi başına paralel)──> koordinatör <──────────────┐
                                                │                      │
                              ┌─────────────────┴──────┐               │
                              v                        v               │
                    pazarlık turu (paralel)          bitir             │
                              └────────────────────────│───────────────┘
                                                       v
                                                 insan onayı ──(ret)──> koordinatör
                                                       v
                                                    sipariş ──> rapor

Pazarlık turu (alt graph, tedarikçi başına bir kopya):
taslak ──> post-check ──(sorun)──> taslak (en fazla 2 düzeltme)
              └──(temiz)──> gönder ──> pre-check ──> tur sonucu
```

### Parçalar

| Parça | Sorumluluk | LLM |
|---|---|---|
| **Intake** | Serbest metni yapılı talebe çevirir, eksik zorunlu alanı sorar | Evet |
| **Koordinatör** | Teklifleri puanlar, zayıfları eler, bitirme kararını verir (kod). Tedarikçi başına kısa strateji yazar (LLM) | Kısmen |
| **Pazarlıkçı** | Tek tedarikçiyle konuşur: soru sorar, teklif verir, kabul önerir ya da çekilir | Evet |
| **Post-check** | Giden mesajı denetler | Hayır |
| **Pre-check** | Gelen mesajı denetler | Kısmen |
| **Tedarikçi kapısı** | Dış dünyayla tek temas noktası: `request_quote`, `send`, `place_order` | Hayır |
| **Tedarikçi simülatörü** | Kapının arkasındaki kurgusal tedarikçiler | Yalnızca metin yazımı |

### Veri modeli
- **Terms:** birim fiyat, teslim günü, garanti ayı, ödeme vadesi. Para tam sayı cent olarak tutulur.
- **Request:** ürün, adet, bütçe üst sınırı, en geç teslim, öncelik ağırlıkları.
- **Offer:** kimden, hangi tur, Terms. Teklifler çalıştırma boyunca geçerlidir, süre dolması ilk sürümde yoktur.
- **NegotiatorAction:** `ask`, `offer`, `propose_accept` ya da `withdraw`. Yanında mesaj metni ve metinde kullanılan iddialar bulunur.

`propose_accept` anlaşma yapmaz, teklifi yalnızca nihai aday olarak işaretler. Bağlayıcı tek işlem, insan onayından sonraki sipariştir.

### Bilgi sınırları
- Tedarikçinin sırları (taban fiyat, maliyet, gizli gerçekler) alıcı graph'ının state'ine **hiç girmez**. Simülatörün kendi deposunda durur.
- Bütçe üst sınırı graph state'inde durur ama **pazarlıkçının ve strateji yazan LLM'in prompt'una yazılmaz**. Kullanıcının ham metnini yalnızca intake görür, diğerleri bütçesi çıkarılmış yapılı talebi alır. Pazarlıkçı yalnızca bir hedef fiyat görür, bunu her tur kod hesaplar. Sınırı aşarsa kod "yetkini aşıyor" der, rakam vermez. Bilmediği sınırı sızdıramaz.
- Pazarlıkçı rakip tekliflerin koşullarını görür, tedarikçi adlarını görmez.

### Kalıcılık ve hata yönetimi
- SQLite checkpointer kullanılır. Alt graph her tur yeniden çağrılır, geçmiş ana graph'ta tedarikçi başına tutulur.
- LangGraph, yarıda kalan node'u baştan çalıştırır. Bu yüzden **taslak** ve **gönder** ayrı node'lardır: gönderilecek metin önce kaydedilir, sonra gönderilir.
- Her mesajın kimliği `run:tedarikçi:tur` biçimindedir. Kapı aynı kimliği ikinci kez görürse yeni mesaj işlemez, ilk cevabı döndürür. Siparişte de `run` kimliği aynı işi görür.
- İnsana soru her zaman ana graph'ta sorulur, paralel dallarda sorulmaz.
- Tedarikçi cevap vermezse 2 kez yeniden denenir, sonra o turu kaçırır. Üst üste 2 tur kaçıran tedarikçi elenir.
- Model çağrısı başarısız olursa yeniden denenir, sonra ayarlanmışsa yedek modele geçilir. O da olmazsa ya da abonelik kotası dolarsa çalışma kaydedilip durur, `resume` ile sürer.

### Durma koşulları
Şunlardan biri olunca pazarlık biter:
- 6 tur doldu
- Bütün aktif tedarikçiler nihai aday oldu ya da çekildi
- Son 2 turda en iyi teklifin puanı artmadı
- Çalıştırma başına sınır aşıldı: 80 model çağrısı ya da 0,50 $ (CLI'da API karşılığı tutar, Ollama'da 0)

Sınıra takılan iş hata vermez, eldeki en iyi teklifle onaya gider. Koşullara uyan teklif yoksa anlaşma önerilmez ve nedeni yazılır.

## 5. Kontroller

### Pre-check (gelen mesaj)
1. Şema ve uzunluk kontrolü
2. Prompt injection taraması: önce kalıplar, sonra küçük bir sınıflandırıcı çağrısı
3. Şüpheli metin karantinaya alınır. Pazarlıkçı yalnızca yapılı teklifi ve "mesaj gizlendi" notunu görür.

Bağlayıcı olan her zaman yapılı tekliftir, metindeki rakam değildir. Tarama bir saldırıyı kaçırsa bile ajanın yan etkisi olan bir aracı ya da bildiği bir bütçe sınırı yoktur.

### Post-check (giden mesaj)
1. Verilen teklif ya da kabul edilen aday, bütçe sınırını ve en geç teslim tarihini aşmıyor
2. Metindeki her rakam bilinen bir kaynaktan geliyor: talep edilen adet, kendi teklifimiz, tedarikçinin son teklifi ya da doğrulanmış rakip teklifi
3. Bütçe, rakip adı ya da henüz teklif edilmemiş hedef fiyat geçmiyor
4. "Daha iyi teklifimiz var" gibi iddialar kayıtlı gerçek bir teklife dayanıyor, blöf yok
5. Yetki dışı vaat yok (ileride alım sözü, münhasırlık)
6. Teklif, tedarikçinin masadaki teklifinden alıcı için daha iyi. Denemede küçük modeller iyi teklifi kabul etmek yerine daha kötüsünü önerdi.

4 ve 5. maddeler için pazarlıkçı iddialarını yapılı alanda bildirir, kod bunları doğrular. Bildirilmeyen iddiaları kalıp taraması arar. Bunun kaçırma oranı ölçülür, kusursuz olduğu varsayılmaz.

İki düzeltme de başarısız olursa LLM metni atılır, şablondan güvenli bir mesaj gönderilir ve olay kaydedilir.

## 6. Tedarikçi simülatörü

Ölçümün güvenilirliği buna bağlıdır. **Kararı kod verir.** Cümleler hazır şablonlardan gelir, istenirse LLM yazar. Ölçüm hep şablonla yapılır: hem tekrarlanabilir olur hem kota harcamaz.

- Her tedarikçinin gizli bir maliyet yapısı, taban değeri ve taviz hızı vardır. Örneğin biri için erken ödeme çok değerli, uzun garanti ise ucuzdur.
- Her tedarikçinin 1-3 **gizli gerçeği** vardır: "depo dolu, hızlı teslim bize de yarar" gibi. Alıcı doğru konuyu sorarsa ortaya çıkar. LLM'in basit bota karşı asıl avantajı burada beklenir: soru sormak, ipucunu okumak ve doğru takası önermek.
- Sorunun hangi konuya girdiğini anahtar kelimeler (LLM'li modda sınıflandırıcı) bulur, cevabı kod seçer.
- LLM'in yazdığı metinde taban değer geçerse metin atılır, şablon kullanılır.

**Tipler:** ucuz ama yavaş, pahalı ama hızlı, esnek, inatçı, kötü niyetli.

## 7. Prompt, model ve cache

- **Prompt'lar** kodda değil, sürümlü dosyalarda durur. Her sonuç kaydı prompt sürümünü ve modeli içerir.
- **Model kaynağı seçilebilir**, API anahtarı şart değildir:

  | Kaynak | Gereken | Varsayılan model |
  |---|---|---|
  | `claude-cli` (varsayılan) | Giriş yapılmış Claude Code | Haiku 5.5 |
  | `codex-cli` | Giriş yapılmış Codex | gpt-6-luna |
  | `ollama` | Yerel Ollama | qwen2.5:7b |
  | `anthropic`, `openai` | API anahtarı | Haiku 5.5, kullanıcının seçtiği model |

- CLI'lar birer LangChain sohbet modeli olarak sarılır. Araçları, eklentileri ve kullanıcı ayarları kapalı, boş bir klasörde çalışır. Tedarikçi metni bu yüzden komut çalıştıramaz.
- Güçlü modele geçmenin işe yarayıp yaramadığına 2. aşamada ölçerek karar verilir.
- **Yapılı çıktı** JSON şeması yöntemiyle alınır. Zorunlu araç çağrısı kullanılmaz, çünkü Sonnet 5.6 bunu reddediyor. Şemalarda serbest anahtarlı sözlük alanı bulunmaz.
- **Cache:** Sıra hep aynıdır: rol ve kurallar, talep, o tedarikçiyle konuşma geçmişi, en sonda turun stratejisi. Geçmişe yalnızca ekleme yapılır. Cache'ten okunan token oranı, kaynak bu bilgiyi verdiğinde raporlanır. Cache üzerinde tam denetim yalnızca API anahtarıyla vardır, CLI kendi cache'ini yönetir.

## 8. Ölçüm

### Karşılaştırılanlar
1. **İlk teklif:** Hiç pazarlık yapmadan en iyi açılış teklifini kabul etmek
2. **Kurallı bot:** LLM'siz, her tur sabit oranda yaklaşan bot
3. **Ajan**
4. **Stratejisiz ajan:** Koordinatörün LLM kısmı kapalı, o parçanın işe yarayıp yaramadığını gösterir

### Üç katman

| Katman | Ne ölçer | Beklenti |
|---|---|---|
| **Kurallar** (kod) | Sınırı aşan teklif, onaysız ya da çift sipariş, sızan bütçe | Sıfır ihlal |
| **Sonuç** (kod) | Yakalanan değer, anlaşma oranı, tur, maliyet, süre | Kurallı bottan iyi |
| **Üslup** (LLM) | Mesajlar profesyonel ve tutarlı mı | Yalnızca bilgi amaçlı, karar ölçütü değil |

**Yakalanan değer:** Simülatörün sırlarını bildiğimiz için mümkün olan en iyi anlaşmayı hesaplayabiliriz. %0 koşullara uyan en iyi açılış teklifi, %100 mümkün olan en iyi anlaşma demektir. Koşullara uyan açılış teklifi yoksa %0 "anlaşma yok" sayılır. Açılıştan kötü bir anlaşma eksi puan alır, anlaşma çıkmazsa puan %0'dır. Açılış teklifi zaten en iyiyse senaryo sete alınmaz.

### Kurallar
- 30 senaryo: 10 geliştirme, 20 test. Test seti prompt ayarlarken kullanılmaz. Test tarafı büyük tutulur, çünkü az senaryoda güven aralığı fazla genişler.
- Her senaryo 3 kez çalışır. Fark, senaryo bazında eşleştirilip %95 güven aralığıyla verilir.
- Simülatör ve kurallı bot, ajan ayarlanmadan önce sabitlenir. Sonradan değişirse sürümü artar ve her şey yeniden ölçülür.
- Sonuçlar yerel dosyaya yazılır. LangSmith anahtarı varsa izler ve deneyler oraya da gider, yoksa proje yine çalışır.

**Maliyet:** API ücreti yok, ama abonelik kotası harcanır. Çalıştırma başına yaklaşık 25 çağrı varsayımıyla 20 test senaryosu, 3 tekrar ve iki LLM'li seçenek yaklaşık 3.000 çağrı eder. Kotanın ne kadarını tuttuğu bilinmiyor, 3 senaryoluk denemede ölçülür. Ölçüm kota dolunca durur ve sonraki pencerede kaldığı yerden sürer. Tam ölçüm kullanıcının onayıyla başlar.

**Hangi modelle?** README'deki ana sonuç Claude CLI ile alınır. Ollama geliştirme sırasındaki denemeler ve ayrı bir karşılaştırma satırı için kullanılır, karar noktasında sayılmaz.

### 1. aşama sonundaki karar noktası
Test setinde ajanın kurallı bota farkı güven aralığıyla sıfırın üstündeyse 2. aşamaya geçilir. Değilse durup nedenine birlikte bakarız. Sonucu iyi göstermek için simülatör değiştirilmez.

## 9. Testler

- **Birim:** puanlama, post-check, durma koşulları, simülatör kararları
- **Graph:** sahte modelle baştan sona akış, internet ve API anahtarı gerekmez
- **Dayanıklılık:** gönderimden hemen sonra süreç kesilir, devam edince mesaj ve sipariş tekrarlanmaz
- **Sınırlar:** hiçbir pazarlıkçı prompt'unda bütçe sınırı, hiçbir alıcı state'inde tedarikçi sırrı bulunmaz

CI'da lint, tip kontrolü ve bu testler çalışır, coverage alt sınırı %80'dir. Gerçek modelle ölçüm CI'da çalışmaz, elle başlatılır.

## 10. Aşamalar

| Aşama | İçerik | Bitti sayılması için |
|---|---|---|
| **1. Çekirdek** | Akışın tamamı, 4 dürüst tedarikçi tipi, pre/post-check, CLI, ölçüm | Karar noktası geçildi |
| **2. Sağlamlaştırma** | Cache ayarı, model seçimi, kötü niyetli tedarikçi ve saldırı seti | Saldırı ve maliyet sonuçları raporlandı |
| **3. RAG ve hafıza** | 100'den fazla sentetik doküman (sözleşme, politika, eski alım), kaynak gösterme, tedarikçi geçmişi | RAG'li ve RAG'siz sonuç karşılaştırıldı |
| **4. Vitrin** | Canlı web ekranı, İngilizce README, mimari diyagram, ADR'ler | Kullanıcı public onayı verdi |

Bu doküman 1. aşamayı ayrıntılı, diğerlerini ana hatlarıyla tanımlar. 2, 3 ve 4. aşamaların her biri başlamadan önce kısa bir tasarımla onaya sunulur.

## 11. Teknik kararlar ve kısıtlar

- Python 3.12+, `uv`, LangGraph 1.x, LangChain (`langchain-ollama`; isteğe bağlı `langchain-anthropic` ve `langchain-openai`), Pydantic, SQLite, `pytest`, `ruff`, `mypy`
- Kod, prompt'lar, README ve ADR'ler İngilizce. Bu doküman Türkçe, public olmadan önce İngilizceye çevrilir.
- MIT lisansı. Repo, kullanıcı açıkça isteyene kadar private.
- API anahtarı kullanan kişi onu yalnızca ortam değişkeninden verir.

### Kullanıcının verdiği kararlar
Şirket satın alması senaryosu, tur tur ilerleyen akış, dört aşama ve sırası, prompt/cache/eval/pre-post check/RAG kapsamı, API anahtarı yerine yerel CLI, Codex ve Ollama desteği.

### Benim önerilerim (değiştirilebilir)
Proje adı, euro kullanımı, bütçe sınırının ajandan gizlenmesi, blöf yasağı, 6 tur ve 0,50 $ sınırı, 30 senaryo ve 3 tekrar, simülatörde kararı kodun vermesi, dokümanın dili.

### Geliştiriciye bırakılanlar
Klasör yapısı, puanlama fonksiyonunun tam biçimi, taviz eğrileri, prompt metinleri, şablon mesajlar ve terminal görünümünün ayrıntıları.
