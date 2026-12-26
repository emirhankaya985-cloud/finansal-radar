import os
import tempfile
import unittest
from pathlib import Path

from app.calendar_sync import load_custom_events, parse_ics_events
from app.db import Database
from app.economic import parse_ff_calendar
from app.indicators import evaluate_45_indicators
from app.markets import WATCHLIST, compute_rsi, score_asset
from app.news import parse_google_news_rss
from app.ntfy import send_high_impact_alerts
from app.price_reaction import compute_price_reaction
from app.report_engine import build_master_report, compute_pivots, compute_tp_sl
from app.sec_feed import fetch_sec_filings
from app.watchlist import load_tradingview_watchlist, parse_tradingview_entry


class FinansalRadarTests(unittest.TestCase):
    def test_watchlist_covers_bist_nasdaq_crypto(self):
        self.assertIn("BIST", WATCHLIST)
        self.assertIn("NASDAQ", WATCHLIST)
        self.assertIn("CRYPTO", WATCHLIST)

    def test_rsi_and_scoring(self):
        closes = [100 + i * 0.5 for i in range(60)]
        rsi = compute_rsi(closes, 14)
        self.assertIsNotNone(rsi)
        price, change_pct, rsi14, trend, score = score_asset(closes)
        self.assertGreater(price, 100)
        self.assertEqual(trend, "BULLISH")
        self.assertGreaterEqual(score, 65)

    def test_sqlite_db_roundtrip_and_idempotent_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(database_url="", sqlite_path=Path(tmp) / "test.db")
            self.assertEqual(db.backend, "sqlite")
            saved = db.upsert_snapshots(
                [
                    {
                        "symbol": "BTC-USD",
                        "market": "CRYPTO",
                        "name": "Bitcoin",
                        "price": 95000.0,
                        "change_pct": 2.1,
                        "rsi14": 58.2,
                        "trend": "BULLISH",
                        "score": 82,
                    }
                ]
            )
            self.assertEqual(saved, 1)
            rows = db.list_snapshots(market="CRYPTO")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["symbol"], "BTC-USD")

            # Idempotent calendar upsert (no duplicates)
            ev = {
                "event_id": "abc123",
                "title": "FED FOMC",
                "event_date": "2027-01-28",
                "category": "MACRO_US",
                "impact": "HIGH",
                "source": "market_calendar",
            }
            db.upsert_calendar_events([ev, ev])
            self.assertEqual(len(db.list_calendar_events()), 1)

    def test_calendar_ics_and_custom_events(self):
        sample_ics = "BEGIN:VEVENT\nSUMMARY:FOMC Toplantisi\nDTSTART:20270128T190000Z\nEND:VEVENT"
        parsed = parse_ics_events(sample_ics)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["event_date"], "2027-01-28")
        custom = load_custom_events()
        self.assertGreaterEqual(len(custom), 1)

    def test_tradingview_watchlist_parser(self):
        self.assertEqual(parse_tradingview_entry("NASDAQ:NVDA"), ("NASDAQ", "NVDA"))
        self.assertEqual(parse_tradingview_entry("BIST:THYAO"), ("BIST", "THYAO.IS"))
        self.assertEqual(parse_tradingview_entry("BINANCE:BTCUSDT"), ("CRYPTO", "BTC-USD"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tv.txt"
            p.write_text("# comment\nNASDAQ:AAPL,BIST:ASELS,NASDAQ:AAPL,BINANCE:ETHUSDT\n", encoding="utf-8")
            grouped = load_tradingview_watchlist(p)
            self.assertEqual(len(grouped["NASDAQ"]), 1)
            self.assertEqual(grouped["BIST"][0][0], "ASELS.IS")
            self.assertEqual(grouped["CRYPTO"][0][0], "ETH-USD")

    def test_calendar_api_fail_closed_auth(self):
        import server

        client = server.app.test_client()
        prev = os.environ.pop("RADAR_API_TOKEN", None)
        try:
            self.assertEqual(client.get("/api/calendar").status_code, 503)
            os.environ["RADAR_API_TOKEN"] = "test-secret-token"
            self.assertEqual(client.get("/api/calendar").status_code, 401)
            self.assertEqual(client.get("/api/calendar", headers={"Authorization": "Bearer wrong"}).status_code, 401)
            self.assertEqual(client.get("/api/calendar", headers={"Authorization": "Bearer test-secret-token"}).status_code, 200)
        finally:
            if prev is None:
                os.environ.pop("RADAR_API_TOKEN", None)
            else:
                os.environ["RADAR_API_TOKEN"] = prev

    def test_google_news_rss_parser_and_sec_guard(self):
        rss = "<rss><channel><item><title>NVDA Bilanco</title><link>https://example.com/1</link><pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"
        items = parse_google_news_rss(rss, symbol="NVDA", limit=3)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["symbol"], "NVDA")

        prev = os.environ.pop("SEC_USER_AGENT", None)
        try:
            events, status = fetch_sec_filings(["NVDA"])
            self.assertEqual(events, [])
            self.assertEqual(status, "skipped_no_sec_user_agent")
        finally:
            if prev is not None:
                os.environ["SEC_USER_AGENT"] = prev

    def test_macro_calendar_ntfy_guard_and_price_reaction(self):
        parsed = parse_ff_calendar([
            {"country": "USD", "impact": "High", "title": "CPI y/y", "date": "2027-01-14T13:30:00Z"},
            {"country": "JPY", "impact": "High", "title": "BOJ", "date": "2027-01-14T03:00:00Z"},
            {"country": "TRY", "impact": "Low", "title": "Minor", "date": "2027-01-14T07:00:00Z"},
        ])
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["category"], "MACRO_USD")

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(database_url="", sqlite_path=Path(tmp) / "ntfy.db")
            prev = os.environ.pop("NTFY_TOPIC", None)
            try:
                res = send_high_impact_alerts(parsed, db)
                self.assertEqual(res["status"], "skipped_no_topic")
            finally:
                if prev is not None:
                    os.environ["NTFY_TOPIC"] = prev

        # Price reaction: completed vs pending
        done = compute_price_reaction("2026-12-20", [("2026-12-19", 100.0), ("2026-12-21", 105.0)])
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["reaction_pct"], 5.0)
        pending = compute_price_reaction("2026-12-26", [("2026-12-25", 100.0)])
        self.assertEqual(pending["status"], "pending")
        self.assertIsNone(pending["reaction_pct"])

    def test_cookie_login_watchlist_and_sources_crud(self):
        import server

        client = server.app.test_client()
        prev = os.environ.get("RADAR_API_TOKEN")
        os.environ["RADAR_API_TOKEN"] = "super-secret-2026"
        try:
            # Unauthenticated blocked
            self.assertEqual(client.get("/api/markets").status_code, 401)
            self.assertEqual(client.get("/api/watchlist").status_code, 401)

            # Login sets signed HTTP-only cookie
            r = client.post("/api/login", json={"password": "super-secret-2026"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(client.get("/api/markets").status_code, 200)

            # Watchlist add & delete
            r_add = client.post("/api/watchlist", json={"market": "BIST", "symbol": "FROTO", "name": "Ford Otosan"})
            self.assertEqual(r_add.status_code, 200)
            self.assertEqual(r_add.get_json()["symbol"], "FROTO.IS")
            r_del = client.delete("/api/watchlist/FROTO.IS")
            self.assertEqual(r_del.status_code, 200)
            self.assertTrue(r_del.get_json()["deleted"])

            # Custom source add & delete
            r_src = client.post("/api/sources", json={"name": "TradingView", "url": "https://www.tradingview.com", "category": "CHART"})
            self.assertEqual(r_src.status_code, 200)
            sid = r_src.get_json()["source_id"]
            self.assertTrue(client.delete(f"/api/sources/{sid}").get_json()["deleted"])

            # Logout clears cookie
            client.post("/api/logout")
            self.assertEqual(client.get("/api/markets").status_code, 401)
        finally:
            if prev is None:
                os.environ.pop("RADAR_API_TOKEN", None)
            else:
                os.environ["RADAR_API_TOKEN"] = prev

    def test_master_report_engine(self):
        piv = compute_pivots(110.0, 90.0, 100.0)
        self.assertEqual(piv["PP"], 100.0)
        lv = compute_tp_sl(100.0, "BULLISH")
        self.assertGreater(lv["TP1"], 100.0)
        self.assertLess(lv["SL"], 100.0)
        rep = build_master_report(
            [{"symbol": "THYAO.IS", "market": "BIST", "name": "THY", "price": 300.0, "change_pct": 2.0, "rsi14": 55.0, "trend": "BULLISH", "score": 80}],
            [],
        )
        self.assertEqual(rep["summary"]["total"], 1)
        self.assertEqual(rep["top_picks"][0]["signal"], "GÜÇLÜ AL")

    def test_45_indicator_engine(self):
        closes = [100.0 + i * 0.6 for i in range(220)]
        opens = [c - 0.3 for c in closes]
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        vols = [100000.0 + i * 500 for i in range(220)]
        res = evaluate_45_indicators(opens, highs, lows, closes, vols)
        self.assertEqual(res["total_indicators"], 45)
        self.assertEqual(len(res["matrix"]), 45)
        self.assertGreaterEqual(res["score"], 75)
        self.assertGreaterEqual(res["pos_count"], 34)


if __name__ == "__main__":
    unittest.main()
