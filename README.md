# Akademik Bağ Haritası

Fizikçilerin kimlerle makale yazdığını ve kimlerle aynı bölümde çalıştığını gösteren arama sitesi.

| Renk | Bağ |
|---|---|
| Mavi | Aynı kurum, ortak makale var |
| Turuncu | Farklı kurum, ortak makale var |
| Yeşil (içi boş) | Aynı kurum, ortak makale yok |

## Nasıl çalışır

`.github/workflows/site.yml` her gece (ve her push'ta) şunları yapar:

1. `scripts/fetch.py` — [OpenAlex](https://openalex.org)'ten bölümlerin makalelerini toplar. Yalnızca adresinde fizik bölümü geçen yazarların makaleleri alınır. Günlük kota dolarsa durur, ertesi gece kaldığı yerden sürer. Ham veri `data` dalında saklanır.
2. `scripts/build.py` — aynı ismi taşıyan kayıtları (ortak kurum veya ortak çevre varsa) tek kişide birleştirir, bağları ve sayfa verisini üretir.
3. Depo herkese açıksa siteyi GitHub Pages'te yayımlar.

Kapsam dışındaki kişi ve kurumlar tarayıcıdan OpenAlex'e sorularak anlık gösterilir.

## Ayarlar

- **Üniversite eklemek:** `config/universities.json` dosyasına yeni kayıt ekleyin. Yönetici ve kadro bilgisi de buradadır, kaynak bağlantısıyla yazılır.
- **Tam veri toplamak:** anahtarsız kullanımda OpenAlex her sorgunun yalnızca ilk 100 makalesini verir. Ücretsiz OpenAlex anahtarını Settings → Secrets and variables → Actions altında `OPENALEX_API_KEY` adıyla ekleyin.
- **Yıllar, alanlar, yazar sınırı:** `scripts/fetch.py` başındaki sabitler. Türkiye 2015'ten, dünya 2020'den başlar; 30'dan çok yazarlı makaleler tanışıklık sayılmaz.

## Yerelde denemek

```
python scripts/fetch.py --budget 50 && python scripts/build.py
python -m unittest discover -s tests && node --test tests/*.test.mjs
python -m http.server -d site
```
