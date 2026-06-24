from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from main import app


class MainApiTests(unittest.TestCase):
    def test_health_endpoints(self) -> None:
        with TestClient(app) as client:
            health = client.get("/health")
            api_health = client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        self.assertEqual(api_health.status_code, 200)
        self.assertTrue(api_health.json()["ok"])


if __name__ == "__main__":
    unittest.main()
