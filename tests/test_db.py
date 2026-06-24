from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backend.db as db


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "arcagent-test.sqlite3"
        self.path_patch = patch.object(db, "DB_PATH", self.db_path)
        self.path_patch.start()
        db.init_db([{"name": "Example", "url": "https://example.com", "active": 1, "monitor_enabled": 1}])

    def tearDown(self) -> None:
        self.path_patch.stop()
        self.tempdir.cleanup()

    def test_asset_and_product_round_trip(self) -> None:
        asset = db.get_asset_by_url("https://example.com")
        self.assertIsNotNone(asset)
        asset_id = asset["id"]
        result = db.upsert_product(
            asset_id,
            {
                "product_name": "Sample Product",
                "product_url": "https://example.com/products/sample",
                "description": "Sample description",
                "price": 12.5,
                "original_price": None,
                "discounted_price": None,
                "discount_percent": None,
                "has_discount": False,
                "stock_status": "in stock",
                "image_urls": ["https://example.com/image.jpg"],
            },
            source_model="llama-3.3-70b-versatile",
            confidence_flag=1,
            status="SUCCESS",
        )
        self.assertEqual(result["product_name"], "Sample Product")
        rows = db.list_products(asset_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["product_url"], "https://example.com/products/sample")
        self.assertEqual(rows[0]["image_urls"], ["https://example.com/image.jpg"])

    def test_usage_log_counts_rows(self) -> None:
        db.log_usage("groq", "llama-3.3-70b-versatile", asset_id=1, product_url="https://example.com/p/1")
        db.log_usage("groq", "llama-3.3-70b-versatile", asset_id=1, product_url="https://example.com/p/2")
        self.assertEqual(db.count_usage("groq"), 2)


if __name__ == "__main__":
    unittest.main()
