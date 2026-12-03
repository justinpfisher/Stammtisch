"""Offline-only tests: none of these call the OneSignal or GitHub network."""
import contextlib
import copy
import datetime as dt
import hashlib
import importlib.util
import io
import json
import pathlib
import unittest
import uuid
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("col_push_sender", ROOT / "scripts/col-push-delivery.py")
sender = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sender)
DATA = json.loads((ROOT / "data/celebration.json").read_text(encoding="utf-8"))
APP = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
COMMIT = "a" * 40


def history_page(records=(), **overrides):
    page = {"notifications": list(records), "total_count": len(records), "offset": 0, "limit": 50}
    return io.BytesIO(json.dumps({**page, **overrides}).encode())


def history_record(**fields):
    return {"app_id": APP, "id": str(uuid.uuid4()),
            "queued_at": int(dt.datetime.now(dt.timezone.utc).timestamp()) - 1,
            "headings": {"en": "An unrelated fictional notice"}, **fields}


class FakeLedger:
    def __init__(self, state=None, fail_after_send=False, number=1):
        self.record = {"number": number, "body": sender.body(state)} if state else None
        self.updates = []
        self.fail_after_send = fail_after_send

    def find(self):
        return self.record

    def create(self, state):
        self.record = {"number": 1, "body": sender.body(state)}
        return self.record

    def update(self, issue, state):
        self.updates.append(copy.deepcopy(state))
        if self.fail_after_send and len(self.updates) == 2:
            raise RuntimeError("simulate lost ledger acknowledgement")
        self.record["body"] = sender.body(state)


class CoLPushTests(unittest.TestCase):
    def test_material_digest_ignores_only_the_publishers_timestamp_noise(self):
        copy_data = copy.deepcopy(DATA)
        copy_data["capturedAt"] = "tomorrow"
        copy_data["asOf"] = "2026-10-08"
        self.assertEqual(sender.digest(copy_data), sender.digest(DATA))
        copy_data["members"][0]["score"] += 1
        self.assertNotEqual(sender.digest(copy_data), sender.digest(DATA))

    def event_data(self, points=54, born="1980-01-01", position=2):
        old = copy.deepcopy(DATA)
        event_date = (dt.date.fromisoformat(DATA["asOf"]) + dt.timedelta(days=1)).isoformat()
        pick = old["members"][0]["picks"][1]
        pick.update(name="Pilot Example", born=born, pick=position, marker=None,
                    counted=False, dateOfPassing=None, needsReview=False)
        for field in ("actualDeathDate", "actualDeathSource", "dateSource", "allocationDecision"):
            pick.pop(field, None)
        newer = copy.deepcopy(old)
        pick = newer["members"][0]["picks"][1]
        pick.update(points=points, counted=True, dateOfPassing=event_date,
                    actualDeathDate=event_date, actualDeathSource={
                        "sourceUrl": "https://example.com/confirmed", "sourceLabel": "Family",
                        "verifiedOn": event_date,
                        "evidenceUrls": ["https://example.com/confirmed", "https://news.example.net/confirmed"]})
        newer["members"][0]["score"] += points
        newer["asOf"] = event_date
        return old, newer

    def state(self, old):
        return {"version": 2, "mode": "live", "last_digest": sender.digest(old),
                "last_commit": COMMIT, "pending": None,
                "seen_events": sender.known_passings(old), "not_before": old["asOf"]}

    def events(self, old, new):
        return sender.event_notifications(old, new, set(sender.known_passings(old)), old["asOf"])

    def test_new_event_has_actual_signed_points_and_person_link(self):
        old, new = self.event_data()
        event, = self.events(old, new)
        self.assertEqual(event["title"], "Celebration of Life: Pilot Example")
        self.assertEqual(event["message"], "Matt receives +54 points.")
        self.assertEqual(event["url"], sender.LINK + "#commemoration-pilot-example-1980-01-01")

    def test_published_compact_evidence_reuses_only_the_matching_confirmation(self):
        old, new = self.event_data()
        member = new["members"][0]
        pick = member["picks"][1]
        source = pick["actualDeathSource"]
        confirmation = {"memberId": member["id"], "name": pick["name"], "born": pick["born"],
                        "actualDeathDate": pick["actualDeathDate"], "sourceUrl": source["sourceUrl"],
                        "evidenceUrls": source.pop("evidenceUrls")}

        def eligible(record, seen=()):
            return sender.event_notifications(old, new, set(seen), old["asOf"], confirmations=[record])

        self.assertEqual(self.events(old, new), [])
        event, = eligible(confirmation)
        self.assertEqual(event["event_id"], sender.identity(pick))
        for bad in ({"memberId": "other"}, {"sourceUrl": "https://example.com/other"},
                    {"actualDeathDate": old["asOf"]}, {"evidenceUrls": [source["sourceUrl"]]}):
            self.assertEqual(eligible({**confirmation, **bad}), [])
        self.assertEqual(eligible(confirmation, [event["event_id"]]), [])
        old["members"][0]["picks"][1]["actualDeathDate"] = pick["actualDeathDate"]
        self.assertEqual(eligible(confirmation), [])

    def test_negative_double_and_centennial_awards(self):
        for points, born, position in [(-2, "1924-01-01", 2), (-4, "1924-01-01", 1),
                                       (20, "1926-01-01", 50), (108, "1980-01-01", 1)]:
            old, new = self.event_data(points, born, position)
            event, = self.events(old, new)
            self.assertIn(format(points, "+g") + " points", event["message"])

    def test_shared_allocations_report_every_actual_recipient(self):
        old, new = self.event_data(12)
        template = old["members"][0]["picks"][1]
        old["members"][3]["picks"][1].update(name=template["name"], born=template["born"])
        new["members"][3]["picks"][1].update(copy.deepcopy(new["members"][0]["picks"][1]))
        new["members"][3]["picks"][1].update(id="ken-4", pick="BB", points=13)
        new["members"][3]["score"] += 13
        for m in (new["members"][0], new["members"][3]):
            m["picks"][1]["allocationDecision"] = "Group approved split: Matt 12, Ken 13."
        event, = self.events(old, new)
        self.assertEqual(event["message"], "Ken +13; Matt +12 points.")

    def test_missing_disputed_unawarded_or_inconsistent_points_do_not_send(self):
        changes = [{"points": None}, {"points": True}, {"points": float('nan')},
                   {"points": 55}, {"counted": False}, {"needsReview": True},
                   {"disputed": True}, {"pointsConfirmed": False}, {"actualDeathSource": None},
                   {"dateOfPassing": None}]
        for change in changes:
            old, new = self.event_data()
            new["members"][0]["picks"][1].update(change)
            with self.subTest(change=change):
                self.assertEqual(self.events(old, new), [])

    def test_ordinary_score_corrections_and_historical_records_do_not_send(self):
        corrected = copy.deepcopy(DATA)
        corrected["members"][0]["score"] += 1
        self.assertEqual(self.events(DATA, corrected), [])
        old, new = self.event_data()
        new["members"][0]["picks"][1]["actualDeathDate"] = "2026-09-01"
        self.assertEqual(self.events(old, new), [])
        old, new = self.event_data()
        old["members"][0]["picks"][1]["actualDeathDate"] = new["members"][0]["picks"][1]["actualDeathDate"]
        self.assertEqual(self.events(old, new), [])
        old, new = self.event_data()
        seen = {sender.identity(new["members"][0]["picks"][1])}
        self.assertEqual(sender.event_notifications(old, new, seen, old["asOf"]), [])

    def test_disabled_site_and_unauthorized_modes_rejected(self):
        disabled = {"schemaVersion": 1, "mode": "off", "oneSignalAppId": "",
                    "audience": "any_visitor_who_opts_in", "source": "celebration_of_life_only"}
        with self.assertRaises(ValueError):
            sender.configuration(disabled, "public")
        pilot = {**disabled, "mode": "pilot", "oneSignalAppId": APP}
        self.assertEqual(sender.configuration(pilot, "pilot"), APP)
        with self.assertRaises(ValueError):
            sender.configuration(pilot, "public")

    def test_public_push_targets_the_existing_segment_on_web_only(self):
        result = sender.payload(APP, "CoL standings updated", "test-id")
        self.assertEqual(result["included_segments"], ["Total Subscriptions"])
        self.assertIs(result["isAnyWeb"], True)
        for platform in ("isIos", "isAndroid", "isHuawei", "isWP_WNS", "isAdm"):
            self.assertIs(result[platform], False)
        self.assertNotIn("include_subscription_ids", result)
        self.assertEqual(result["app_id"], APP)
        self.assertEqual(result["url"], sender.LINK)
        self.assertEqual(result["target_channel"], "push")

    def test_pilot_rejects_missing_or_invalid_device_allowlist(self):
        for invalid in ([], ["not-a-uuid"], [APP] * 11):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    sender.payload(APP, "test", "key", invalid)
        result = sender.payload(APP, "test", "key", [APP])
        self.assertEqual(result["include_subscription_ids"], [APP])
        self.assertNotIn("included_segments", result)

    def test_public_mode_first_seeds_and_never_broadcasts_old_updates(self):
        ledger = FakeLedger()
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "send", side_effect=AssertionError("sent")):
            status = sender.live(DATA, COMMIT, APP, "placeholder", ledger)
        self.assertEqual(status, "seeded_without_sending")
        state = sender.parse(ledger.record["body"])
        self.assertEqual(state["last_digest"], sender.digest(DATA))
        self.assertEqual(state["last_result"], "seeded")
        self.assertIsNone(state["pending"])

    def test_initial_checkpoint_does_not_seed_from_unpublished_site(self):
        ledger = FakeLedger()
        with mock.patch.object(sender.verify, "same_public_register", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "Cannot seed"):
                sender.live(DATA, COMMIT, APP, "unused", ledger)
        self.assertIsNone(ledger.record)

    def test_no_change_does_not_attempt_a_send(self):
        state = self.state(DATA)
        with mock.patch.object(sender, "send", side_effect=AssertionError("sent")):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "unused", FakeLedger(state)), "no_change")

    def test_post_publish_gate_prevents_premature_notification(self):
        old, current = self.event_data()
        state = self.state(old)
        with mock.patch.object(sender.verify, "same_public_register", return_value=False), \
             mock.patch.object(sender, "send", side_effect=AssertionError("sent")):
            with self.assertRaisesRegex(RuntimeError, "has not caught up"):
                sender.live(current, COMMIT, APP, "unused", FakeLedger(state))

    def test_retry_reuses_uuid_after_unknown_send_acknowledgement(self):
        old, current = self.event_data()
        state = self.state(old)
        ledger = FakeLedger(state, fail_after_send=True)
        keys = []
        def fake_send(api_key, packet):
            keys.append(packet["idempotency_key"])
            return "accepted"
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "send", side_effect=fake_send):
            with self.assertRaisesRegex(RuntimeError, "lost ledger"):
                sender.live(current, COMMIT, APP, "test", ledger)
            self.assertEqual(sender.live(current, COMMIT, APP, "test", ledger), "accepted")
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(str(__import__("uuid").UUID(keys[0], version=4)), keys[0])
        self.assertEqual(sender.parse(ledger.record["body"])["last_digest"], sender.digest(current))

    def test_expired_pending_retry_stops_to_avoid_duplicate_send(self):
        old = copy.deepcopy(DATA)
        old["members"][2]["score"] += 2
        old_date = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=26)).isoformat()
        state = self.state(old)
        state["pending"] = {"digest": sender.digest(DATA), "commit": COMMIT,
                            "created_at": old_date, "events": []}
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "send", side_effect=AssertionError("sent")):
            with self.assertRaisesRegex(RuntimeError, "idempotency retry window"):
                sender.live(DATA, COMMIT, APP, "test", FakeLedger(state))


    def test_legacy_checkpoint_migrates_without_historical_send(self):
        state = {"version": 1, "mode": "live", "last_digest": sender.digest(DATA),
                 "last_commit": COMMIT, "pending": None}
        ledger = FakeLedger(state)
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "send", side_effect=AssertionError("sent")):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "unused", ledger), "seeded_without_sending")
        self.assertEqual(sender.parse(ledger.record["body"])["version"], 2)

    def test_points_can_be_confirmed_later_without_losing_or_repeating_event(self):
        old, current = self.event_data()
        incomplete = copy.deepcopy(current)
        incomplete["members"][0]["picks"][1]["pointsConfirmed"] = False
        ledger = FakeLedger(self.state(old))
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "send", return_value="accepted") as send:
            self.assertEqual(sender.live(incomplete, COMMIT, APP, "unused", ledger), "no_confirmed_new_events")
            send.assert_not_called()
            self.assertEqual(sender.live(current, COMMIT, APP, "unused", ledger), "accepted")
            self.assertEqual(sender.live(current, COMMIT, APP, "unused", ledger), "no_change")
            corrected = copy.deepcopy(current)
            corrected["members"][0]["score"] += 1
            self.assertEqual(sender.live(corrected, COMMIT, APP, "unused", ledger), "no_confirmed_new_events")
            self.assertEqual(send.call_count, 1)

    def test_onesignal_acknowledgements_fail_closed_on_unexpected_errors(self):
        key = "test-only-key"
        packet = sender.payload(APP, "test-only message", "test-id", [APP])
        no_match = ["All included players are not subscribed"]
        cases = [
            ({"id": APP}, "accepted"),
            ({"id": APP, "errors": {"invalid_player_ids": [APP]}}, "accepted_partial"),
            ({"id": APP, "errors": {"invalid_aliases": {"external_id": ["fixture"]}}}, "accepted_partial"),
            ({"id": "", "errors": no_match, "recipients": 0}, "no_recipients"),
            ({"id": "", "errors": no_match}, "no_recipients"),
            ({"id": "", "errors": no_match, "external_id": "test-id"}, "no_recipients"),
        ]
        for response, expected in cases:
            with self.subTest(response=response), mock.patch.object(
                    sender, "urlopen", return_value=io.BytesIO(
                        json.dumps(response).encode("utf-8"))):
                self.assertEqual(sender.send(key, packet), expected)
        for response in [
            {"id": "", "recipients": 0, "errors": ["Invalid targeting"]},
            {"id": "", "errors": no_match, "recipients": 3},
            {"id": "", "errors": no_match, "recipients": False},
            {"id": "", "errors": no_match, "recipients": 0.0},
            {"id": "", "errors": no_match, "recipients": None},
            {"id": "", "errors": no_match, "external_id": "other-request"},
            {"id": "", "errors": no_match, "unexpected": True},
            {"id": "fixture malformed identifier"},
            {"id": "aaaaaaaa-bbbb-7ccc-8ddd-eeeeeeeeeeee"},
            {"id": "aaaaaaaa-bbbb-4ccc-0ddd-eeeeeeeeeeee"},
            {"id": [APP]},
            {"id": APP, "errors": ["fixture unexpected provider details"]},
            {"id": APP, "errors": {"fixture unknown": [APP]}},
            {"errors": ["Other provider failure"]},
            {"id": None},
            {},
            [],
        ]:
            with self.subTest(response=response), mock.patch.object(
                    sender, "urlopen", return_value=io.BytesIO(
                        json.dumps(response).encode("utf-8"))):
                with self.assertRaisesRegex(sender.OneSignalUnknownResponse, "Unexpected OneSignal response"):
                    sender.send(key, packet)
        with mock.patch.object(sender, "urlopen", return_value=io.BytesIO(b"fixture non-JSON provider data")):
            with self.assertRaises(sender.OneSignalUnknownResponse) as error:
                sender.send(key, packet)
            self.assertNotIn("fixture", str(error.exception))

    def pending_pair(self):
        state = self.state(DATA)
        state["pending"] = {"digest": sender.digest(DATA), "commit": COMMIT,
                            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "events": [
            {"title": f"Fictional alert {index}", "message": "Fictional event", "url": sender.LINK,
             "event_id": f"fictional-event-{index}", "idempotency_key": f"fictional-key-{index}", "result": None}
            for index in range(2)
        ]}
        return state

    def test_held_pending_keys_stop_before_provider_and_preserve_ledger(self):
        state = self.pending_pair()
        fingerprints = {hashlib.sha256(event["idempotency_key"].encode()).hexdigest()
                        for event in state["pending"]["events"]}
        reordered = copy.deepcopy(state)
        reordered["pending"]["events"].reverse()
        changed_public = copy.deepcopy(DATA)
        changed_public["members"][0]["score"] += 1

        with mock.patch.object(sender, "HELD_PUSH_KEYS", fingerprints), mock.patch.object(
                sender.verify, "same_public_register") as verify, mock.patch.object(sender, "send") as send:
            cases = [(state, DATA), (reordered, changed_public)]
            acknowledged = copy.deepcopy(state)
            acknowledged["pending"]["recovery_run"] = "123"
            for event in acknowledged["pending"]["events"]:
                event["result"] = "no_recipients"
            cases.append((acknowledged, DATA))
            for index in range(2):
                mixed = copy.deepcopy(state)
                mixed["pending"]["events"][index]["idempotency_key"] = "unrelated-key"
                cases.append((mixed, DATA))
            for pending_state, current in cases:
                ledger = FakeLedger(pending_state)
                original = copy.deepcopy(ledger.record)
                self.assertEqual(sender.live(current, COMMIT, APP, "fixture", ledger), "pending_held_for_review")
                self.assertEqual(ledger.record, original)
                self.assertEqual(ledger.updates, [])
            ledger = FakeLedger(acknowledged, number=18)
            with self.assertRaisesRegex(RuntimeError, "exact held batch is unavailable"):
                sender.live(DATA, COMMIT, APP, "fixture", ledger, reissue_run="124")
            self.assertEqual(ledger.updates, [])
            verify.assert_not_called()
            send.assert_not_called()

        unrelated = self.pending_pair()
        for event in unrelated["pending"]["events"]:
            event["idempotency_key"] += "-unrelated"
        with mock.patch.object(sender, "HELD_PUSH_KEYS", fingerprints), mock.patch.object(
                sender.verify, "same_public_register", return_value=True), mock.patch.object(
                sender, "send", return_value="accepted") as send:
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", FakeLedger(unrelated)), "accepted")
            self.assertEqual(send.call_count, 2)

    def test_pending_pair_can_advance_only_after_a_definitive_first_result(self):
        state = self.pending_pair()

        with mock.patch.object(sender.verify, "same_public_register", return_value=True):
            for receipt, exception in [
                ({"id": "invalid fixture ID"}, sender.OneSignalUnknownResponse),
                ({"id": APP, "errors": {"invalid_player_ids": [APP]}}, sender.OneSignalPartialDelivery),
            ]:
                with self.subTest(receipt=receipt), mock.patch.object(
                        sender, "urlopen", return_value=io.BytesIO(json.dumps(receipt).encode())) as network:
                    ledger = FakeLedger(state)
                    with self.assertRaises(exception):
                        sender.live(DATA, COMMIT, APP, "fixture", ledger)
                    network.assert_called_once()
                    self.assertEqual(ledger.updates, [])
                    self.assertEqual(sender.parse(ledger.record["body"])["pending"], state["pending"])

            receipts = [{"id": "", "errors": ["All included players are not subscribed"]}, {"id": APP}]
            with mock.patch.object(sender, "urlopen", side_effect=[
                    io.BytesIO(json.dumps(receipt).encode()) for receipt in receipts]) as network:
                ledger = FakeLedger(state)
                self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "accepted")
                self.assertEqual([json.loads(call.args[0].data)["idempotency_key"]
                                  for call in network.call_args_list], ["fictional-key-0", "fictional-key-1"])
                self.assertEqual(ledger.updates[0]["pending"]["events"][0]["result"], "no_recipients")
                self.assertIsNone(sender.parse(ledger.record["body"])["pending"])

    @contextlib.contextmanager
    def reissue_fixture(self):
        picks = [{"name": f"Fictional Person {i}", "born": "1980-01-01",
                  "dateOfPassing": "2026-12-02", "counted": True} for i in range(2)]
        current = {"year": 2026, "asOf": "2026-12-02", "members": [{"picks": picks}]}
        state = {"version": 2, "mode": "live", "last_digest": "b" * 64, "last_commit": "c" * 40,
                 "seen_events": [], "not_before": "2026-12-01"}
        pending = {"digest": sender.digest(current), "commit": COMMIT,
                   "created_at": "2026-12-02T07:05:15+00:00", "recovery_run": "123",
                   "events": [{"event_id": sender.identity(pick), "title": pick["name"],
                               "message": "Fictional points", "url": sender.LINK + "#" + sender.anchor(pick),
                               "idempotency_key": str(uuid.uuid4()), "result": "no_recipients"}
                              for pick in picks]}
        state["pending"] = pending
        originals = [sender.payload(APP, e["message"], e["idempotency_key"],
                                    title=e["title"], url=e["url"], held_recovery=True)
                     for e in pending["events"]]
        fingerprints = {hashlib.sha256(e["idempotency_key"].encode()).hexdigest() for e in pending["events"]}
        history_since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)

        def empty_history(request, **_):
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.full_url, f"{sender.BASE}?app_id={APP}&limit=50&offset=0")
            return history_page()

        with mock.patch.multiple(sender, HELD_BATCH_CREATED=pending["created_at"],
                                 HELD_HISTORY_SINCE=history_since,
                                 HELD_BATCH_RECOVERY_RUN="123", HELD_PUSH_KEYS=fingerprints,
                                 HELD_REISSUE_ORDER=tuple(sender.identity(pick) for pick in reversed(picks)),
                                 HELD_BATCH_DIGEST=sender.held_batch_fingerprint(pending, originals)), \
             mock.patch.object(sender.verify, "same_public_register", return_value=True) as verify:
            with mock.patch.object(sender, "urlopen", side_effect=empty_history):
                yield state, current, verify

    def test_reissue_verifies_both_new_provider_receipts_and_disarms(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, number=18)
            original = state["pending"]
            seen_requests = []
            receipt = {}

            def network(req, **_):
                if req.full_url == f"{sender.BASE}?app_id={APP}&limit=50&offset=0":
                    self.assertEqual(req.get_method(), "GET")
                    self.assertEqual(ledger.updates, [])
                    return history_page([history_record()])
                if req.get_method() == "POST":
                    packet = json.loads(req.data)
                    seen_requests.append(packet)
                    persisted = sender.parse(ledger.record["body"])
                    self.assertEqual(persisted["pending"], original)
                    reservations = persisted[sender.HELD_REISSUE]["events"]
                    self.assertEqual(len(reservations), 2)
                    self.assertEqual(packet["idempotency_key"], reservations[len(seen_requests) - 1]["idempotency_key"])
                    self.assertEqual(packet["headings"]["en"], original["events"][2 - len(seen_requests)]["title"])
                    if len(seen_requests) == 2:
                        self.assertEqual(reservations[0]["result"], "accepted")
                    self.assertNotIn(packet["idempotency_key"], {e["idempotency_key"] for e in original["events"]})
                    self.assertEqual(packet["app_id"], APP)
                    self.assertEqual(packet["included_segments"], ["Total Subscriptions"])
                    self.assertEqual(packet["target_channel"], "push")
                    self.assertTrue(packet["isAnyWeb"])
                    self.assertTrue(all(packet[k] is False for k in ("isIos", "isAndroid", "isHuawei", "isWP_WNS", "isAdm")))
                    message_id = str(uuid.uuid4())
                    receipt.update(id=message_id, app_id=APP, headings=packet["headings"], contents=packet["contents"])
                    return io.BytesIO(json.dumps({"id": message_id}).encode())
                self.assertIn(receipt["id"] + "?app_id=" + APP, req.full_url)
                return io.BytesIO(json.dumps(receipt).encode())

            with mock.patch.object(sender, "urlopen", side_effect=network) as provider:
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456"),
                                 "held_reissue_both_provider_receipts_verified")
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="457"),
                                 "held_reissue_already_complete")
                self.assertEqual([c.args[0].get_method() for c in provider.call_args_list],
                                 ["GET", "POST", "GET", "POST", "GET"])
            stored = sender.parse(ledger.record["body"])
            self.assertIsNone(stored["pending"])
            self.assertEqual(stored[sender.HELD_REISSUE]["original"], original)
            self.assertEqual([r["result_run"] for r in stored[sender.HELD_REISSUE]["events"]], ["456", "456"])
            self.assertEqual(stored["seen_events"], sorted(e["event_id"] for e in original["events"]))
            self.assertEqual(stored["last_commit"], state["last_commit"])
            self.assertEqual(stored["last_digest"], state["last_digest"])

    def test_reissue_stops_before_reserving_if_a_matching_alert_is_queued(self):
        with self.reissue_fixture() as (state, current, _):
            event = state["pending"]["events"][0]
            for identity in ({"headings": {"en": event["title"]}},
                             {"web_url": event["url"]},
                             {"contents": {"en": event["message"]}}):
                with self.subTest(fields=list(identity)), mock.patch.object(
                        sender, "urlopen", return_value=history_page([history_record(
                            send_after=int(dt.datetime.now(dt.timezone.utc).timestamp()) + 3600,
                            completed_at=None, **identity)])) as provider, mock.patch.object(
                        sender, "create_message") as create:
                    ledger = FakeLedger(state, number=18)
                    with self.assertRaises(sender.OneSignalPriorMatch):
                        sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                    self.assertEqual(ledger.updates, [])
                    self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger),
                                     "pending_held_for_review")
                    provider.assert_called_once()
                    create.assert_not_called()

    def test_reissue_stops_before_reserving_if_history_coverage_is_incomplete(self):
        with self.reissue_fixture() as (state, current, _), mock.patch.object(sender, "create_message") as create:
            cases = (history_page([history_record()], total_count=51),
                     history_page(offset=50),
                     history_page([history_record(queued_at=None)]),
                     history_page([history_record(app_id=str(uuid.uuid4()))]),
                     history_page([history_record(queued_at=1), history_record(queued_at=2)]))
            for reply in cases:
                with mock.patch.object(sender, "urlopen", return_value=reply) as provider:
                    ledger = FakeLedger(state, number=18)
                    with self.assertRaises(sender.OneSignalHistoryUnavailable):
                        sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                    self.assertEqual(ledger.updates, [])
                    provider.assert_called_once()
            with mock.patch.object(sender, "HELD_HISTORY_SINCE",
                                   dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=31)), mock.patch.object(
                    sender, "urlopen") as provider:
                ledger = FakeLedger(state, number=18)
                with self.assertRaises(sender.OneSignalHistoryUnavailable):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                self.assertEqual(ledger.updates, [])
                provider.assert_not_called()
            create.assert_not_called()

    def test_reissue_refuses_mismatch_before_reserving(self):
        with self.reissue_fixture() as (state, current, verify), mock.patch.object(sender, "create_message") as send:
            for field, change in (("title", "Changed fictional title"), ("result", None),
                                  ("idempotency_key", str(uuid.uuid4()))):
                altered = copy.deepcopy(state)
                altered["pending"]["events"][0][field] = change
                ledger = FakeLedger(altered, number=18)
                with self.assertRaises(RuntimeError):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                self.assertEqual(ledger.updates, [])
            for app, number, public in ((str(uuid.uuid4()), 18, True), (APP, 19, True), (APP, 18, False)):
                verify.return_value = public
                ledger = FakeLedger(state, number=number)
                with self.assertRaises(RuntimeError):
                    sender.live(current, COMMIT, app, "fictional", ledger, reissue_run="456")
                self.assertEqual(ledger.updates, [])
            send.assert_not_called()

    def test_reissue_never_sends_without_reading_back_both_reservations(self):
        with self.reissue_fixture() as (state, current, _), mock.patch.object(sender, "create_message") as send:
            ledger = FakeLedger(state, number=18)
            original = copy.deepcopy(ledger.record)
            with mock.patch.object(ledger, "find", side_effect=[ledger.record, original]):
                with self.assertRaisesRegex(RuntimeError, "checkpoint could not be read back"):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
            send.assert_not_called()

    def test_reissue_resumes_uncertain_packet_without_repeating_recorded_acceptance(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, number=18)
            with mock.patch.object(sender, "create_message", side_effect=[
                    ("accepted", str(uuid.uuid4())), sender.OneSignalUnknownResponse(),
                    ("accepted", str(uuid.uuid4()))]) as send, mock.patch.object(sender, "verify_created_message"):
                with self.assertRaises(sender.OneSignalUnknownResponse):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                held = sender.parse(ledger.record["body"])
                self.assertEqual(held["pending"], state["pending"])
                self.assertEqual([e["result"] for e in held[sender.HELD_REISSUE]["events"]], ["accepted", None])
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger), "pending_held_for_review")
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="457"),
                                 "held_reissue_both_provider_receipts_verified")
                calls = [c.args[1] for c in send.call_args_list]
                self.assertEqual(calls[1], calls[2])
                self.assertNotEqual(calls[0]["idempotency_key"], calls[1]["idempotency_key"])

    def test_reissue_reopens_create_receipt_and_retries_view_only(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, number=18)
            message_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
            receipts = {}
            methods = []

            def network(request, **_):
                method = request.get_method()
                methods.append(method)
                if request.full_url == f"{sender.BASE}?app_id={APP}&limit=50&offset=0":
                    self.assertEqual(method, "GET")
                    return history_page()
                if method == "POST":
                    packet = json.loads(request.data)
                    message_id = message_ids[len(receipts)]
                    receipts[message_id] = {"id": message_id, "app_id": APP,
                                            "headings": packet["headings"], "contents": packet["contents"]}
                    return io.BytesIO(json.dumps({"id": message_id}).encode())
                message_id = request.full_url.split("/")[-1].split("?", 1)[0]
                saved = sender.parse(ledger.record["body"])[sender.HELD_REISSUE]["events"]
                self.assertIn(message_id, [item.get("message_id") for item in saved])
                if methods == ["GET", "POST", "GET", "POST", "GET"]:
                    raise TimeoutError("Fictional View timeout")
                return io.BytesIO(json.dumps(receipts[message_id]).encode())

            with mock.patch.object(sender, "urlopen", side_effect=network):
                with self.assertRaises(TimeoutError):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                saved_state = sender.parse(ledger.record["body"])
                self.assertEqual(saved_state["pending"], state["pending"])
                self.assertEqual([r["result"] for r in saved_state[sender.HELD_REISSUE]["events"]],
                                 ["accepted", None])
                ledger = FakeLedger(saved_state, number=18)
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger), "pending_held_for_review")
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="457"),
                                 "held_reissue_both_provider_receipts_verified")
            self.assertEqual(methods, ["GET", "POST", "GET", "POST", "GET", "GET"])

    def test_reissue_retry_after_lost_ledger_ack_uses_same_key(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, fail_after_send=True, number=18)
            with mock.patch.object(sender, "create_message", side_effect=[
                    ("accepted", APP), ("accepted", APP), ("accepted", str(uuid.uuid4()))]) as send, \
                 mock.patch.object(sender, "verify_created_message") as view:
                with self.assertRaisesRegex(RuntimeError, "lost ledger"):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                view.assert_not_called()
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="457"),
                                 "held_reissue_both_provider_receipts_verified")
                packets = [c.args[1] for c in send.call_args_list]
                self.assertEqual(len(packets), 3)
                self.assertEqual(packets[0], packets[1])
                self.assertNotEqual(packets[1]["idempotency_key"], packets[2]["idempotency_key"])

    def test_reissue_failures_do_not_unblock_later_alerts_or_restart(self):
        for outcome, message_id in (("accepted_partial", APP), ("unknown", APP), ("no_recipients", None)):
            with self.subTest(outcome=outcome), self.reissue_fixture() as (state, current, _):
                ledger = FakeLedger(state, number=18)
                with mock.patch.object(sender, "create_message", return_value=(outcome, message_id)) as send, \
                     mock.patch.object(sender, "verify_created_message") as view:
                    for run in ("456", "457"):
                        with self.assertRaisesRegex(RuntimeError, "unresolved provider result"):
                            sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run=run)
                    self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger),
                                     "pending_held_for_review")
                    self.assertEqual(send.call_count, 1)
                    view.assert_not_called()
                held = sender.parse(ledger.record["body"])
                self.assertEqual(held["pending"], state["pending"])
                self.assertEqual([e["result"] for e in held[sender.HELD_REISSUE]["events"]], [outcome, None])
                self.assertEqual(held[sender.HELD_REISSUE]["events"][0].get("message_id"), message_id)
                held[sender.HELD_REISSUE]["original"] = held.pop("pending")
                self.assertEqual(sender.live(current, COMMIT, APP, "fictional", FakeLedger(held, number=18)),
                                 "pending_held_for_review")

    def test_reissue_refuses_expired_or_changed_reservation_before_retry(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, number=18)
            with mock.patch.object(sender, "create_message", side_effect=sender.OneSignalUnknownResponse()) as create:
                with self.assertRaises(sender.OneSignalUnknownResponse):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                create.assert_called_once()
                self.assertEqual(create.call_args.args[1]["headings"]["en"], state["pending"]["events"][1]["title"])
            held = sender.parse(ledger.record["body"])
            with mock.patch.object(sender, "create_message") as send:
                changed_time = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).isoformat()
                for field, value in (("created_at", "2000-01-01T00:00:00Z"),
                                     ("created_at", changed_time), ("packet_digest", "0" * 64)):
                    altered = copy.deepcopy(held)
                    altered[sender.HELD_REISSUE][field] = value
                    with self.assertRaises(RuntimeError):
                        sender.live(current, COMMIT, APP, "fictional", FakeLedger(altered, number=18),
                                    reissue_run="457")
                send.assert_not_called()

    def test_reissue_stops_before_second_create_on_first_acceptance_readback_failure(self):
        with self.reissue_fixture() as (state, current, _):
            ledger = FakeLedger(state, number=18)
            find = ledger.find
            def stale_acceptance():
                real = find()
                saved = sender.parse(real["body"])
                reservations = saved.get(sender.HELD_REISSUE, {}).get("events", [])
                if reservations and reservations[0]["result"] == "accepted":
                    return {**real, "body": sender.body(state)}
                return real

            with mock.patch.object(ledger, "find", side_effect=stale_acceptance), mock.patch.object(
                    sender, "create_message", return_value=("accepted", APP)) as create, mock.patch.object(
                    sender, "verify_created_message"):
                with self.assertRaisesRegex(RuntimeError, "checkpoint could not be read back"):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
                create.assert_called_once()
            self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger), "pending_held_for_review")

    def test_reissue_archives_verified_receipts_after_register_change_and_expiry(self):
        with self.reissue_fixture() as (state, current, site):
            ledger = FakeLedger(state, number=18)
            update = ledger.update

            def fail_archive(issue, candidate):
                if candidate["pending"] is None:
                    raise RuntimeError("Fictional archive write interrupted")
                update(issue, candidate)

            with mock.patch.object(ledger, "update", side_effect=fail_archive), mock.patch.object(
                    sender, "create_message", side_effect=[("accepted", APP), ("accepted", str(uuid.uuid4()))]), \
                 mock.patch.object(sender, "verify_created_message"):
                with self.assertRaisesRegex(RuntimeError, "archive write interrupted"):
                    sender.live(current, COMMIT, APP, "fictional", ledger, reissue_run="456")
            saved = sender.parse(ledger.record["body"])
            self.assertEqual(saved["pending"], state["pending"])
            self.assertEqual(sender.live(current, COMMIT, APP, "fictional", ledger), "pending_held_for_review")
            self.assertTrue(all(sender.verified_reissue_receipt(r) for r in saved[sender.HELD_REISSUE]["events"]))

            changed = {**current, "year": 2027}
            site.reset_mock()
            with mock.patch.object(sender, "create_message") as create, mock.patch.object(
                    sender, "verify_created_message") as view, mock.patch.object(
                    sender, "key_is_fresh", return_value=False) as fresh:
                damaged = copy.deepcopy(saved)
                damaged[sender.HELD_REISSUE]["events"][1].pop("message_id")
                with self.assertRaisesRegex(RuntimeError, "recorded reissue receipts"):
                    sender.live(changed, COMMIT, APP, None, FakeLedger(damaged, number=18), reissue_run="457")
                reopened = FakeLedger(saved, number=18)
                self.assertEqual(sender.live(changed, COMMIT, APP, None, reopened, reissue_run="457"),
                                 "held_reissue_both_provider_receipts_verified")
                self.assertEqual(sender.live(changed, COMMIT, APP, None, reopened, reissue_run="458"),
                                 "held_reissue_already_complete")
                stale = FakeLedger(saved, number=18)
                before_archive = copy.deepcopy(stale.record)
                with mock.patch.object(stale, "find", side_effect=[stale.record, before_archive]):
                    with self.assertRaisesRegex(RuntimeError, "checkpoint could not be read back"):
                        sender.live(changed, COMMIT, APP, None, stale, reissue_run="459")
                self.assertEqual(sender.live(changed, COMMIT, APP, None, stale, reissue_run="460"),
                                 "held_reissue_already_complete")
                create.assert_not_called()
                view.assert_not_called()
                fresh.assert_not_called()
                site.assert_not_called()
            final = sender.parse(reopened.record["body"])
            self.assertIsNone(final["pending"])
            self.assertEqual(final[sender.HELD_REISSUE]["original"], state["pending"])
            self.assertEqual(final["last_commit"], state["last_commit"])
            self.assertEqual(final["last_digest"], state["last_digest"])

            def eligible(previous, data, seen, not_before, *, confirmations):
                self.assertIs(previous, current)
                self.assertEqual(seen, set(sender.HELD_REISSUE_ORDER))
                return [{"event_id": "fictional-unrelated", "title": "Later fictional alert",
                         "message": "Fictional points", "url": sender.LINK}]

            with mock.patch.object(sender, "historical", return_value=current) as historical, mock.patch.object(
                    sender, "event_notifications", side_effect=eligible), mock.patch.object(
                    sender, "send", return_value="accepted") as ordinary:
                self.assertEqual(sender.live(changed, COMMIT, APP, "fictional", reopened), "accepted")
                historical.assert_called_once_with(state["last_commit"])
                ordinary.assert_called_once()
                self.assertEqual(ordinary.call_args.args[1]["headings"]["en"], "Later fictional alert")

    def test_held_reissue_rejects_automatic_and_rerun_context(self):
        import os
        import sys
        context = {"COL_PUSH_DELIVERY_MODE": "live", "GITHUB_EVENT_NAME": "workflow_dispatch",
                   "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ATTEMPT": "1",
                   "GITHUB_REPOSITORY": "justinpfisher/Stammtisch",
                   "GITHUB_ACTOR": "justinpfisher", "GITHUB_RUN_ID": "123"}
        for key, value in [("GITHUB_EVENT_NAME", "workflow_run"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("GITHUB_ACTOR", "other-fixture-user"), ("GITHUB_REF", "refs/heads/other")]:
            with self.subTest(key=key), mock.patch.dict(os.environ, {**context, key: value}, clear=True), mock.patch.object(
                    sys, "argv", ["col-push-delivery.py", "--action", "reissue-held-378"]), mock.patch.object(sender, "urlopen") as network:
                with self.assertRaisesRegex(ValueError, "owner-authorized main workflow dispatch"):
                    sender.main()
                network.assert_not_called()

    def test_pilot_does_not_report_success_without_subscribed_devices(self):
        import os
        import sys
        with mock.patch.dict(os.environ, {
                "COL_PUSH_DELIVERY_MODE": "pilot",
                "COL_PUSH_ONESIGNAL_API_KEY": "test-only-key",
                "COL_PUSH_TEST_SUBSCRIPTION_IDS": json.dumps([APP]),
                }, clear=True), mock.patch.object(
                sender, "configuration", return_value=APP), mock.patch.object(
                sender, "send", return_value="no_recipients"), mock.patch.object(
                sys, "argv", ["col-push-delivery.py", "--action", "pilot-test"]):
            with self.assertRaisesRegex(RuntimeError, "not accepted for all test devices"):
                sender.main()

    def test_pilot_does_not_report_success_on_partial_acceptance(self):
        import os
        import sys
        with mock.patch.dict(os.environ, {
                "COL_PUSH_DELIVERY_MODE": "pilot",
                "COL_PUSH_ONESIGNAL_API_KEY": "test-only-key",
                "COL_PUSH_TEST_SUBSCRIPTION_IDS": json.dumps([APP]),
                }, clear=True), mock.patch.object(
                sender, "configuration", return_value=APP), mock.patch.object(
                sender, "send", return_value="accepted_partial"), mock.patch.object(
                sys, "argv", ["col-push-delivery.py", "--action", "pilot-test"]):
            with self.assertRaisesRegex(sender.OneSignalPartialDelivery, "not accepted for all test devices"):
                sender.main()



if __name__ == "__main__":
    unittest.main()

