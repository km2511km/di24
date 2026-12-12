"""Tests fuer llm_fallback.py: NIM primär, Gemini Fallback bei 404/429/5xx/Timeout."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import llm_fallback as lf


def nim_ok(text="NIM-Antwort"):
    return 200, {"choices": [{"message": {"content": text}}]}


def gemini_ok(text="Gemini-Antwort"):
    return 200, {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def http_error(status, message="fehler"):
    return status, {"error": {"message": message}}


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.env = {"NVIDIA_API_KEY": "test-nim", "GEMINI_API_KEY": "test-gemini"}

    def _run(self, responses, **kwargs):
        with mock.patch.dict(os.environ, self.env, clear=False), mock.patch.object(
            lf, "_post_json", side_effect=responses
        ) as mocked:
            text, meta = lf.generate("sys", "user", **kwargs)
        return text, meta, mocked

    def test_nim_success_no_fallback(self):
        text, meta, mocked = self._run([nim_ok("hallo von NIM")])
        self.assertEqual(text, "hallo von NIM")
        self.assertEqual(meta["provider"], "nvidia_nim")
        self.assertFalse(meta["fallback"])
        self.assertEqual(mocked.call_count, 1)

    def test_nim_404_falls_back_to_gemini_fast(self):
        text, meta, mocked = self._run([http_error(404), gemini_ok("fallback")])
        self.assertEqual(text, "fallback")
        self.assertEqual(meta["provider"], "google_gemini")
        self.assertEqual(meta["model"], lf.GEMINI_FAST[0])
        self.assertTrue(meta["fallback"])
        self.assertIn("404", meta["primary_error"])
        self.assertEqual(mocked.call_count, 2)

    def test_nim_429_then_gemini_500_then_second_fast_model(self):
        text, meta, _ = self._run(
            [http_error(429), http_error(500), gemini_ok("zweites modell")]
        )
        self.assertEqual(text, "zweites modell")
        self.assertEqual(meta["model"], lf.GEMINI_FAST[1])
        self.assertTrue(meta["fallback"])

    def test_deep_chain_falls_back_to_fast_models(self):
        responses = [http_error(404)]
        responses += [http_error(404, "nicht freigegeben") for _ in lf.GEMINI_DEEP]
        responses.append(gemini_ok("trotzdem gemini"))
        text, meta, _ = self._run(responses, deep=True)
        self.assertEqual(text, "trotzdem gemini")
        self.assertEqual(meta["model"], lf.GEMINI_FAST[0])

    def test_all_backends_fail_raises(self):
        responses = [http_error(500)]
        responses += [http_error(503) for _ in lf.GEMINI_FAST]
        with self.assertRaises(lf.LLMError) as ctx:
            with mock.patch.dict(os.environ, self.env, clear=False), mock.patch.object(
                lf, "_post_json", side_effect=responses
            ):
                lf.generate("sys", "user")
        self.assertIn("Beide Backends fehlgeschlagen", str(ctx.exception))

    def test_missing_keys_raise_clear_error(self):
        with mock.patch.dict(
            os.environ, {"NVIDIA_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False
        ):
            with self.assertRaises(lf.LLMError) as ctx:
                lf.generate("sys", "user")
        self.assertIn("kein NVIDIA_API_KEY", str(ctx.exception))
        self.assertIn("kein GEMINI_API_KEY", str(ctx.exception))

    def test_urls_are_clean(self):
        self.assertTrue(lf.NIM_URL.startswith("https://"))
        self.assertTrue(lf.GEMINI_URL.startswith("https://"))
        for url in (lf.NIM_URL, lf.GEMINI_URL):
            self.assertNotIn("](", url)

    def test_cli_selftest_and_dry_run(self):
        with mock.patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(lf.main(["--selftest"]), 0)
            self.assertEqual(lf.main(["--dry-run", "sys", "user"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
