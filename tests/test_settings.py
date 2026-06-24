from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from backend.settings import load_settings


class SettingsTests(unittest.TestCase):
    def test_load_settings_reads_env_overrides(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GROQ_TEXT_MODEL": "llama-3.3-70b-versatile",
                "GROQ_MAX_CALLS_PER_MINUTE": "42",
                "MONITOR_DAY": "2",
                "MONITOR_HOUR": "14",
                "UVICORN_RELOAD": "1",
            },
            clear=False,
        ):
            settings = load_settings()

        self.assertEqual(settings.groq_text_model, "llama-3.3-70b-versatile")
        self.assertEqual(settings.groq_max_calls_per_minute, 42)
        self.assertEqual(settings.monitor_day, 2)
        self.assertEqual(settings.monitor_hour, 14)
        self.assertTrue(settings.uvicorn_reload)


if __name__ == "__main__":
    unittest.main()
