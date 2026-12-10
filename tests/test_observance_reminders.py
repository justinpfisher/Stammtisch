"""Fictional audience and delivery receipts. No provider or GitHub requests."""
import copy
import datetime as dt
import importlib.util
import json
import pathlib
import unittest
import uuid
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("observance_test_reminders",
    pathlib.Path(__file__).resolve().parents[1] / "scripts/observance-reminders.py")
reminders = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reminders)


class Receipts:
    def __init__(self):
        self.state = None
        self.reject_ack = False

    def find(self):
        return self.state

    def slots(self, issue):
        return copy.deepcopy(issue or {})

    def save(self, issue, slots):
        if self.reject_ack and any(row["result"] != "reserved_no_retry" for row in slots.values()):
            raise OSError("fictional write failed")
        self.state = copy.deepcopy(slots)
        return self.state


class ReminderContract(unittest.TestCase):
    def setUp(self):
        self.app = str(uuid.uuid4())
        self.device = str(uuid.uuid4())
        self.now = dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)
        self.records = [
            {"member": member, "decision": "opted-in" if member == "fish" else "declined",
             "verifiedAt": "2026-12-09T14:00:00Z",
             "webSubscriptions": [self.device] if member == "fish" else []}
            for member in sorted(reminders.MEMBERS)]
        self.issue = Receipts()
        self.posts = []
        self.event = {"id": "christisch:2026:catch-up", "title": "Fictional reminder",
                      "text": "Fictional details.", "anchor": "christisch",
                      "opens": 1000, "closes": 4000, "starts": 6000}

    def audience(self):
        return reminders.verified_audience(json.dumps({"appId": self.app, "members": self.records}),
                                           self.app, self.now)

    def accepted(self, data):
        self.assertIn(data["idempotency_key"], {e["key"] for e in self.issue.state.values()})
        self.posts.append(data)
        return "accepted", str(uuid.uuid4())

    def deliver(self, create=None, clock=lambda: 2000):
        return reminders.deliver([self.event], self.issue, self.app, self.audience(),
                                 create or self.accepted, lambda anchor: None, clock)

    def test_blocks_incomplete_ambiguous_or_unconsented_associations(self):
        self.assertEqual(self.audience(), [self.device])
        self.records.pop()
        with self.assertRaises(ValueError):
            self.audience()

    def test_payload_is_existing_app_and_web_devices_only(self):
        self.deliver()
        self.deliver()
        self.assertEqual(len(self.posts), 1)
        data = self.posts[0]
        self.assertEqual(data["app_id"], self.app)
        self.assertEqual(data["include_subscription_ids"], [self.device])
        self.assertNotIn("included_segments", data)
        self.assertTrue(data["isAnyWeb"])
        self.assertFalse(data["isIos"] or data["isAndroid"])
        self.assertTrue(data["url"].endswith("#christisch"))

    def test_unknown_send_and_ack_write_failure_never_replay(self):
        self.issue.reject_ack = True
        with self.assertRaises(OSError):
            self.deliver()
        self.issue.reject_ack = False
        with self.assertRaises(ValueError):
            self.deliver()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.issue.state[self.event["id"]]["result"], "reserved_no_retry")

    def test_stale_pages_calendar_does_not_reserve_or_send(self):
        with patch.object(reminders, "public_read", side_effect=[b'<section id="christisch">', b"stale"]), self.assertRaises(ValueError):
            reminders.deliver([self.event], self.issue, self.app, self.audience(),
                              self.accepted, reminders.check_public, lambda: 2000)
        self.assertIsNone(self.issue.state)
        self.assertEqual(self.posts, [])

    def test_closed_window_writes_and_sends_nothing(self):
        self.deliver(clock=lambda: 4000)
        self.assertIsNone(self.issue.state)
        self.assertEqual(self.posts, [])

    def test_provider_ack_is_not_device_receipt_and_partial_still_holds(self):
        def partial(data):
            self.posts.append(data)
            return "accepted_partial", str(uuid.uuid4())
        with self.assertRaises(ValueError):
            self.deliver(partial)
        with self.assertRaises(ValueError):
            self.deliver()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.issue.state[self.event["id"]]["result"], "accepted_partial")


if __name__ == "__main__":
    unittest.main()
