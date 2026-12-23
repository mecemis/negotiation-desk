# 3. aşama: RAG ve hafıza

**Durum:** onay bekliyor, 2026-12-23. Ana tasarım: [Negotiation Desk](2026-12-23-negotiation-desk-design.md)

## Amaç
Ajan bugün her tedarikçiyi ilk kez görüyor ve ilk iki turu soru sorarak harcıyor. Gerçek bir satın alma ekibi ise eski sözleşmelere ve görüşme notlarına bakar. Bu aşama üç soruyu ölçerek cevaplar:
1. Doğru belge bulunuyor mu?
2. Tedarikçiyi önceden tanımak daha iyi anlaşma getiriyor mu, eski bilgi zarar veriyor mu?
3. Masa kendi pazarlıklarından öğreniyor mu?

**Kapsam dışı:** web ekranı (4. aşama), şirket politikasını belgeden okuyup kural yapmak (sınırlar kodda kalır), PDF okuma.

## Akış
1. Pazarlıktan önce yeni bir düğüm (`recall`) her tedarikçi için depoda arama yapar: garanti, ödeme, teslimat ve pazarlık tarzı. Aramayı kod başlatır, ek model çağrısı yoktur.
2. Bulunan en fazla 4 kısa not, tarih ve kaynak numarasıyla o tedarikçinin pazarlıkçısına verilir. Başka tedarikçinin notu asla karışmaz, bunu kod süzer.
3. Pazarlıkçı cevabını bildiği soruyu sormaz, doğrudan teklif verir. Hangi nota dayandığını yazar. Kod bu numaranın gerçekten verilmiş bir not olduğunu denetler.
4. Onay ekranı ve rapor, kullanılan kaynakları gösterir.
5. Pazarlık bitince kod, öğrenilenleri depoya yazar: tedarikçinin söyledikleri, bir şartın fiyatı ne kadar değiştirdiği, son anlaşma.

**Güvenlik:** Not da dışarıdan gelen metindir, aynı etiketin içine girer. Taramada elenen mesaj hafızaya hiç yazılmaz, yani saldırgan sonraki pazarlığa not bırakamaz. Notlardaki rakamlar "bilinen sayı" sayılmaz, bu yüzden mesaj kontrolü eski fiyatların tedarikçiye sızmasını engeller.

## Belgeler
- **180 sentetik belge:** sözleşme maddesi, görüşme notu, teslimat ve servis kaydı, e-posta özeti. 12 test tedarikçisi için 120, 6 geliştirme tedarikçisi için 60.
- Her belgenin içindeki gerçeği kod seçer, metni Haiku bir kez yazar, kod gerçeğin metinde doğru geçtiğini denetler. Sonra dosyalar dondurulur.
- **Bilerek zorlaştırılır:** Belgelerin bir kısmı konuyla ilgisizdir. Tedarikçilerin dörtte birinde eski bir belge artık yanlıştır, bazılarında yeni belge onu düzeltir, bazılarında düzeltmez. İki tedarikçinin hiç belgesi yoktur.

## Ölçüm

| Soru | Nasıl | Kota |
|---|---|---|
| Doğru belge bulunuyor mu? | 60 soru, doğru belge ilk 3'te mi: kelime araması, anlam araması ve ikisi birlikte | Yok, yerel |
| Bilgi kazandırıyor mu? | 20 yeni senaryo, aynı ajan belgeli ve belgesiz | ~920 Haiku |
| Eski bilgi zarar veriyor mu? | Aynı oyunlar, güncel ve eskimiş belgeli tedarikçiler ayrı raporlanır | Dahil |
| Masa öğreniyor mu? | 8 kez aynı tedarikçilerle ikinci alım, ilkinden kalan hafızayla ve hafızasız | ~550 Haiku |
| Hafızaya saldırı | Düşman tedarikçi ilk alımda not bırakmaya çalışır | Modelsiz test |

**Varsayılan açık olma şartı:** Belgeli ajanın farkının %95 aralığı sıfırın üstünde kalmalı ve hiçbir kural çiğnenmemeli. Kalmazsa özellik seçmeli olur ve sonuç olduğu gibi yayımlanır.

## Yaklaşımlar
- **Seçilen: LangGraph Store (SQLite) ve yerel embedding.** Hafıza ve belgeler aynı depoda, tedarikçiye göre ayrılmış durur. Yeni bağımlılık gerekmiyor, denendi ve çalışıyor (`bge-m3`, Ollama). Kelime araması SQLite FTS5 ile yapılır ve Ollama'sı olmayanlar için de çalışır.
- **Ayrı bir vektör veritabanı (Chroma, Qdrant):** Bilinen isimler, ama 180 belge için ek kurulum ve ikinci bir veri yeri demek.
- **Yalnızca tablo, arama yok:** En basiti. Kendi pazarlık geçmişimize yeter, düz metin sözleşme ve notlara yetmez.

Arama ölçümünde kelime araması yeterli çıkarsa varsayılan o olur.

## Kota
Her satır için ayrı onay istenir. Tahminler pazarlık başına 23 çağrıya dayanır.

| İş | Tahmini çağrı |
|---|---|
| Belgeleri yazdırmak, bir kez | 30 Haiku |
| Geliştirme denemeleri | 300 Haiku |
| Belgeli ve belgesiz, 20 senaryo | 920 Haiku |
| Hafıza, 8 çift alım | 550 Haiku |

## Bitti sayılması için
- Üç sorunun cevabı `evals/results/README.md` içinde, sonuç ne olursa olsun
- Raporda her kullanılan bilginin kaynağı görünür
- Ollama olmadan da çalışır, CI modelsiz ve yeşil
- ADR 6: hafıza neden Store'da ve neden varsayılan açık ya da kapalı
