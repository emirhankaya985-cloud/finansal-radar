# Finansal Radar

BIST, NASDAQ ve Kripto (Coin) piyasalarını tek panelden tarayan, Neon PostgreSQL (veya otomatik lokal SQLite) veritabanı destekli ve Google Takvim (ICS) + ekonomik takvim entegrasyonlu **0 TL** karar destek uygulaması.

## Özellikler
- **Çoklu Piyasa:** BIST (`THYAO.IS`, `ASELS.IS`, ...), NASDAQ (`AAPL`, `NVDA`, `MSFT`, ...), Kripto (`BTC-USD`, `ETH-USD`, `SOL-USD`, ...)
- **Teknik Skorlama:** Günlük değişim %, RSI(14), SMA20/SMA50 trend yönü ve 0–100 teknik skor
- **Veritabanı:** `DATABASE_URL` verildiğinde **Neon PostgreSQL**, verilmediğinde otomatik lokal **SQLite**
- **Takvim Entegrasyonu:** `CALENDAR_ICS_URL` ile kişisel Google Takvim (gizli ICS) + `data/custom_events.json` ekonomik takvim senkronizasyonu
- **0 TL Canlı Yayın:** `render.yaml` ile Render Free (Frankfurt) tek tık Blueprint kurulumu

## Render Free Kurulumu
1. Render panelinde **New → Blueprint** seçin ve `emirhankaya985-cloud/finansal-radar` reposunu bağlayın.
2. Ortam değişkenlerini (isteğe bağlı) girin:
   - `DATABASE_URL`: Neon PostgreSQL bağlantı adresi
   - `CALENDAR_ICS_URL`: Google Takvim gizli `.ics` adresi
3. Deploy sonrası canlı adres: `https://finansal-radar.onrender.com`
