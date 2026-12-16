import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("publication_health", ROOT / "scripts/verify-celebration-publication.py")
health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(health)


class FakeResponse:
    status = 200
    def __init__(self, data):
        self.data = json.dumps(data).encode("utf-8")
    def read(self, size):
        return self.data[:size]
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


class PublicationHealthTests(unittest.TestCase):
    def test_matching_public_json_is_confirmed(self):
        expected = {"year": 2026, "members": [{"score": 107}]}
        with mock.patch.object(health, "urlopen", return_value=FakeResponse(expected)) as open_request:
            self.assertTrue(health.same_public_register(expected, "commit", attempts=1, pause=0))
            req = open_request.call_args.args[0]
            self.assertIn("publication=commit", req.full_url)
            self.assertEqual(req.get_header("Cache-control"), "no-cache")

    def test_stale_public_site_never_confirms_publishing(self):
        expected = {"year": 2026, "members": [{"score": 107}]}
        older = {"year": 2026, "members": [{"score": 109}]}
        with mock.patch.object(health, "urlopen", return_value=FakeResponse(older)):
            self.assertFalse(health.same_public_register(expected, "commit", attempts=2, pause=0))

    def test_publication_waits_for_correct_data_without_logging_values(self):
        expected = {"year": 2026, "members": [{"score": 107}]}
        older = {"year": 2026, "members": [{"score": 109}]}
        with mock.patch.object(health, "urlopen",
                               side_effect=[FakeResponse(older), FakeResponse(expected)]):
            self.assertTrue(health.same_public_register(expected, "commit", attempts=2, pause=0))

    def test_rejects_invalid_or_redirected_public_endpoints(self):
        for url in (
            "http://stammtischbrewery.com/data/celebration.json",
            "https://stammtischbrewery.com.evil.example/data/celebration.json",
            "https://stammtischbrewery.com/secret.json",
        ):
            with self.assertRaises(ValueError):
                health.public_url(url, "abc", 1)

    def test_monitor_entrypoint_rejects_stale_confirmations_even_with_matching_register(self):
        expected = {"year": 2026, "members": [{"score": 107}]}
        details = [{"name": "Fictional Person", "actualDeathAt": "2026-03-01T14:30:00-05:00"}]
        stale = [{"name": "Fictional Person"}]
        with tempfile.TemporaryDirectory() as directory:
            register = pathlib.Path(directory) / "celebration.json"
            confirmations = pathlib.Path(directory) / "celebration-confirmations.json"
            register.write_text(json.dumps(expected), encoding="utf-8")
            confirmations.write_text(json.dumps(details), encoding="utf-8")
            args = ["verify-celebration-publication.py", "--expected", str(register),
                    "--confirmations", str(confirmations), "--commit", "fixture", "--attempts", "1"]
            with (mock.patch.object(sys, "argv", args),
                  mock.patch.object(sys, "stderr", new_callable=io.StringIO) as errors,
                  mock.patch.object(sys, "stdout", new_callable=io.StringIO),
                  mock.patch.object(health, "urlopen", side_effect=[
                      FakeResponse(expected), FakeResponse(stale),
                      FakeResponse(expected), FakeResponse(details)]) as requests):
                self.assertEqual(health.main(), 1)
                self.assertNotIn("Fictional Person", errors.getvalue())
                self.assertEqual(health.main(), 0)
                expected_urls = [health.DEFAULT_URL, health.CONFIRMATIONS_URL] * 2
                self.assertEqual([call.args[0].full_url.split("?")[0] for call in requests.call_args_list],
                                 expected_urls)

    def test_network_error_fails_closed(self):
        with mock.patch.object(health, "urlopen", side_effect=OSError("network unavailable")):
            self.assertFalse(health.same_public_register({"members": []}, "abc", attempts=1, pause=0))


if __name__ == "__main__":
    unittest.main()
