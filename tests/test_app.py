import tempfile
import unittest
from pathlib import Path

from app.calendar_sync import load_custom_events, parse_ics_events
from app.db import Database
from app.markets import WATCHLIST, compute_rsi, score_asset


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

    def test_sqlite_db_roundtrip(self):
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

    def test_calendar_ics_and_custom_events(self):
        sample_ics = "BEGIN:VEVENT\nSUMMARY:FOMC Toplantisi\nDTSTART:20270128T190000Z\nEND:VEVENT"
        parsed = parse_ics_events(sample_ics)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["event_date"], "2027-01-28")
        custom = load_custom_events()
        self.assertGreaterEqual(len(custom), 1)


if __name__ == "__main__":
    unittest.main()
