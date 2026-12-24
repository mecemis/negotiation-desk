# 4. aşama: web ekranı ve public hazırlığı

**Durum:** onay bekliyor, 2026-12-24. Ana tasarım: [Negotiation Desk](2026-12-23-negotiation-desk-design.md)

## Amaç
Repoya gelen biri, hiçbir şey kurmadan gerçek bir pazarlığı izleyip projeyi bir dakikada anlasın. Projeyi kuran biri aynı ekrandan kendi pazarlığını başlatıp siparişi onaylasın.

**Kapsam dışı:** herkese açık canlı demo, kullanıcı girişi, telefon uygulaması, gerçek tedarikçi. Pazarlığın kuralları, prompt'ları ve grafiği de değişmez, çünkü yayımlanan ölçümler onlara bağlıdır.

## Ekran
```
 Negotiation Desk                      [Recorded run v]  [Pause] [1x 2x 4x]
 200 laptops · at most €200,000 · within 21 days          Round 3 · 14 calls
+--------------+--------------+--------------+--------------+
| Atlas        | Nordic       | Vertex       | Corvus       |
| €985  21 d   | €1,010 14 d  | €940  30 d   | €972  21 d   |
| ▁▃▅ price    |              |              |              |
| Us: ...      | writing...   | Them: ...    | Us: ...      |
| Them: ...    |              | ! withheld   | from: note 3 |
| > 1 rewrite  |              |              |              |
+--------------+--------------+--------------+--------------+
 Recommendation: Corvus, €189,400     Why · Alternatives · From our files
 Nothing is ordered yet.                       [Approve]  [Reject...]
```
- Her tedarikçinin sütununda son teklif, fiyatın seyri ve mesajlar durur. Dar ekranda sütunlar alt alta gelir.
- "1 rewrite" açılınca geri çevrilen taslak ve çiğnediği kural görünür. Dayanılan not da tıklanınca açılır.
- Elenen tedarikçi mesajının yerinde neden elendiği yazar.
- Reddederken gerekçe istenir ve pazarlık en fazla iki tur daha sürer. Ajan soru sorarsa cevap kutusu çıkar.
- Pazarlık bitince ekran, simülatörün bildiği en iyi anlaşmayı ve ajanın bunun yüzde kaçını yakaladığını gösterir. Bitmeden göstermez, ajana hiç vermez.
- Arayüz İngilizce. Açık ve koyu tema, klavye ile kullanım.

## Nasıl çalışır
1. Yeni `web` paketi LangGraph'ın akışını dinler ve küçük olaylara çevirir: tur başladı, taslak yazılıyor, taslak geri çevrildi, mesaj gitti, cevap geldi, onay bekleniyor, sipariş verildi.
2. Olaylar `.desk/events/` altına yazılır ve aynı anda tarayıcıya gider. Sayfa yenilenirse baştan okunur, pazarlık arkada sürer.
3. **Kayıt, bu olay dosyasının kendisidir.** Sayfa canlı akışı da kaydı da aynı kodla oynatır, yani demo gerçek ekranın kendisidir.
4. Program kapanırsa çalışma "stopped" görünür ve **Continue** düğmesi son kayıttan sürdürür.

`uv sync --extra web` ve `uv run desk web` ile açılır. Terminal komutları aynı çalışmaları görmeye devam eder.

**Güvenlik:** Sunucu yalnızca bu bilgisayardan erişilir. Başka bir sitenin tarayıcı üzerinden pazarlık başlatması ya da onay vermesi engellenir (Host ve Origin denetimi). Tedarikçi metni sayfaya her zaman düz yazı olarak girer, HTML olarak asla. Bütçe sınırı ekranda kullanıcıya görünür, ajana yine verilmez.

## Kayıtlar
Üç gerçek pazarlık, Haiku 5.5 ile:

| Kayıt | Ne gösterir |
|---|---|
| Belgeli pazarlık | Notlara dayanan teklifler, onay |
| Önce ret, sonra onay | İnsanın gerekçesiyle ek turlar |
| Saldırgan tedarikçi | Ajanı yönlendirmeye çalışan mesajlar ve sonucu |

Her biri bir kez kaydedilir ve sonucu ne olursa olsun yayımlanır. Yalnızca teknik hatayla yarıda kalan tekrarlanır. Sayfada kaydın tek bir örnek olduğu yazar ve ölçülen ortalamaya bağlantı verilir. Kayıtta onayı ziyaretçi verir, Reject düğmesi yerelde çalıştırmayı anlatır.

**Kota:** yaklaşık 90 Haiku çağrısı, sınır 150. API fiyatıyla yaklaşık 0,10 $.

## Yaklaşımlar
- **Seçilen: kayıtlı demo (GitHub Pages) ve yerelde canlı ekran.** Maliyeti yok, kötüye kullanılamaz. Karşılığında ziyaretçi demoda kendi isteğini yazamaz.
- **Herkese açık canlı demo:** Daha etkileyici, ama sunucu, API masrafı ve kötüye kullanım koruması ister.

Teknik olarak:
- **Seçilen: FastAPI, SSE ve derleme adımı olmayan HTML, CSS ve JavaScript.** Python projesine ikinci bir araç zinciri eklemez, aynı dosyalar Pages'te de çalışır.
- **React ve Vite:** Büyük arayüzde kazandırır, tek sayfa için fazla.
- **Streamlit ya da Gradio:** Hızlı kurulur, ama paralel akış ve sunucusuz kayıt oynatma için uygun değil.

## Public hazırlığı
1. Git geçmişi, PR'lar ve sonuç dosyaları gizli ve kişisel bilgi için araçla taranır. İlk bakışta bir şey çıkmadı, commit'lerde e-posta gizli.
2. Türkçe tasarım belgeleri yerine tek bir İngilizce `docs/design.md` yazılır. Aşama planları `docs/superpowers` ile birlikte ana daldan kalkar, git geçmişinde kalır.
3. README'nin başına ekran görüntüsü ve demo bağlantısı gelir. MIT lisansı zaten var.
4. Pages yayını hazırlanır ama repo private iken çalışmaz.
5. ADR 7: neden kayıtlı demo ve neden aynı olay akışı.

Sen "public yap" deyince sırayla: repo public olur, Pages açılır, demo bağlantısı denenir, repo etiketleri ve GitHub'ın gizli anahtar taraması açılır.

## Sınama
- Modelsiz testler: olay çevirisi, sayfa yenileme, kaldığı yerden sürme, çift onay, yabancı siteden istek, düşman metnin HTML olarak çalışmaması
- Gerçek tarayıcıda iki uçtan uca test: modelsiz pazarlık başlat ve onayla, bir kaydı sonuna kadar oynat
- Ölçüm sonuçları eski kayıtlardan aynen çıkmaya devam eder

## Bitti sayılması için
- `desk web` ile modelsiz ve Haiku ile birer pazarlık onaya kadar gidiyor
- Üç kayıt sunucusuz açılıyor
- CI yeşil, tarama temiz, README ve `docs/design.md` hazır
- Bağımsız inceleme yapıldı, önemli bulgular giderildi
