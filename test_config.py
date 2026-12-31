import unittest
from unittest.mock import patch
from main import Config, StartupError


class ConfigTests(unittest.TestCase):
    def test_host_token_only(self):
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "123:example"}, clear=True):
            c = Config.load()
        self.assertEqual(c.token, "123:example")
        self.assertEqual(c.setup_errors, ("OWNER_ID", "API_ID", "API_HASH", "TELETHON_SESSION"))
        self.assertIsNone(c.owner)

    def test_legacy_token_and_full_config(self):
        with patch.dict("os.environ", {"BOT_TOKEN": "123:example", "OWNER_ID":"42",
                "API_ID":"123", "API_HASH":"a"*32, "TELETHON_SESSION":"example"}, clear=True):
            c = Config.load()
        self.assertFalse(c.setup_errors)
        self.assertEqual(c.owner,42)

    def test_invalid_owner_blocks_stats(self):
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN":"123:example","OWNER_ID":"bad"},clear=True):
            self.assertIn("OWNER_ID",Config.load().setup_errors)

    def test_missing_token(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(StartupError, "TELEGRAM_BOT_TOKEN"):
                Config.load()
