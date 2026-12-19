"""Offline-only tests: none of these call the OneSignal or GitHub network."""
import copy
import datetime as dt
import hashlib
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
import uuid
from http.client import IncompleteRead
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("col_push_sender", ROOT / "scripts/col-push-delivery.py")
sender = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sender)
DATA = json.loads((ROOT / "data/celebration.json").read_text(encoding="utf-8"))
APP = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
COMMIT = "a" * 40
NOTICE = "b1b1b1b1-bbbb-4ccc-8ddd-eeeeeeeeeeee"
HANDOFF = {"outcome": "provider_handoff", "provider_ref": sender.message_digest(NOTICE),
           "provider_completed_at": 1765935700}


class FakeLedger:
    def __init__(self, state=None, fail_after_send=False, number=1):
        self.record = {"number": number, "body": sender.body(state)} if state else None
        self.updates = []
        self.reviews = []
        self.fail_after_send = fail_after_send

    def find(self):
        return self.record

    def create(self, state):
        self.record = {"number": 1, "body": sender.body(state)}
        return self.record

    def update(self, issue, state):
        self.updates.append(copy.deepcopy(state))
        if self.fail_after_send and len(self.updates) == 3:
            raise RuntimeError("simulate lost ledger acknowledgement")
        self.record["body"] = sender.body(state)
        return self.record

    def report_delivery(self, event_id, receipt):
        self.reviews.append((event_id, receipt["outcome"]))
        return 123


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

    def provider_view(self, packet, **changes):
        view = {"id": NOTICE, "app_id": APP, "headings": packet["headings"], "contents": packet["contents"],
                "url": packet["url"], "remaining": 0, "completed_at": 1765935700,
                "successful": 3, "failed": 0, "errored": 0}
        return io.BytesIO(json.dumps({**view, **changes}).encode())


    def test_new_drought_points_attach_to_the_genuine_passing_only(self):
        old, new = self.event_data()
        member = new["members"][0]
        pick = member["picks"][1]
        date = new["asOf"]
        new["ruleAwards"] = [{"kind":"drought","id":"drought:2026:"+pick["id"],
            "memberId":member["id"],"name":pick["name"],"pickId":pick["id"],"points":3,
            "thresholdDays":10,"dryDays":12,"multiplier":1,
            "startedAfter":(dt.date.fromisoformat(date)-dt.timedelta(days=13)).isoformat(),"endedOn":date}]
        member["score"] += 3
        event, = self.events(old,new)
        self.assertIn("+57 points",event["message"])
        with_award = copy.deepcopy(new)
        with_award["ruleAwards"][0]["thresholdDays"] -= 1
        with_award["ruleAwards"][0]["points"] += 1
        with_award["members"][0]["score"] += 1
        self.assertEqual(self.events(new,with_award),[])

    def test_new_alert_sends_name_first_with_actual_points_and_person_link(self):
        old, new = self.event_data()
        event, = self.events(old, new)
        self.assertEqual(event["event_id"], "pilot example:1980-01-01")
        ledger = FakeLedger(self.state(old))
        def reply(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            checkpoint = sender.parse(ledger.record["body"])["pending"]["events"][0]
            self.assertEqual(checkpoint["provider_ref"], sender.message_digest(NOTICE))
            self.assertNotIn(NOTICE, ledger.record["body"])
            self.assertIn(f"/{NOTICE}?app_id={APP}", request.full_url)
            return self.provider_view(self.packet)

        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "onesignal_open", side_effect=reply) as provider:
            self.assertEqual(sender.live(new, COMMIT, APP, "test", ledger), "provider_handoff")

        self.assertEqual([item.args[0].get_method() for item in provider.call_args_list], ["POST", "GET"])
        request = provider.call_args_list[0].args[0]
        self.assertEqual(request.get_method(), "POST")
        packet = json.loads(request.data)
        self.assertEqual(packet["headings"], {"en": "Pilot Example: Celebration of Life"})
        self.assertEqual(packet["contents"], {"en": "Matt receives +54 points."})
        self.assertEqual(packet["url"], sender.LINK + "#commemoration-pilot-example-1980-01-01")
        self.assertEqual(packet["idempotency_key"], ledger.updates[0]["pending"]["events"][0]["idempotency_key"])
        state = sender.parse(ledger.record["body"])
        self.assertIn(event["event_id"], state["seen_events"])
        self.assertEqual(state["delivery_receipts"][event["event_id"]]["provider_ref"], sender.message_digest(NOTICE))
        self.assertNotIn(NOTICE, ledger.record["body"])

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
             mock.patch.object(sender, "create_message", side_effect=AssertionError("sent")):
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
        with mock.patch.object(sender, "create_message", side_effect=AssertionError("sent")):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "unused", FakeLedger(state)), "no_change")

    def test_post_publish_gate_prevents_premature_notification(self):
        old, current = self.event_data()
        state = self.state(old)
        with mock.patch.object(sender.verify, "same_public_register", return_value=False), \
             mock.patch.object(sender, "create_message", side_effect=AssertionError("sent")):
            with self.assertRaisesRegex(RuntimeError, "has not caught up"):
                sender.live(current, COMMIT, APP, "unused", FakeLedger(state))

    def test_lost_create_acknowledgement_preserves_the_key_without_reposting(self):
        old, current = self.event_data()
        state = self.state(old)
        ledger = FakeLedger(state, fail_after_send=True)
        keys = []
        def fake_send(api_key, packet):
            keys.append(packet["idempotency_key"])
            return "accepted", NOTICE
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "create_message", side_effect=fake_send), \
             mock.patch.object(sender, "delivery_outcome", return_value=HANDOFF):
            with self.assertRaisesRegex(RuntimeError, "lost ledger"):
                sender.live(current, COMMIT, APP, "test", ledger)
            self.assertEqual(sender.live(current, COMMIT, APP, "test", ledger), "delivery_review_required")
        self.assertEqual(len(keys), 1)
        self.assertEqual(str(uuid.UUID(keys[0], version=4)), keys[0])
        final = sender.parse(ledger.record["body"])
        hold, = final["delivery_holds"].values()
        self.assertEqual(hold["event"]["idempotency_key"], keys[0])
        self.assertEqual(hold["outcome"], "create_unconfirmed")
        self.assertEqual(final["last_digest"], sender.digest(current))

    def test_pending_retry_keeps_its_original_title_and_key(self):
        old, current = self.event_data()
        event, = self.events(old, current)
        prior_title = "Celebration of Life: Pilot Example"
        key = str(uuid.uuid4())
        state = self.state(old)
        state["pending"] = {"digest": sender.digest(current), "commit": COMMIT, "app_id": APP,
                            "reservation_version": 1, "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                            "events": [{**event, "title": prior_title, "idempotency_key": key, "result": None}]}
        ledger = FakeLedger(state)
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "event_notifications") as generate, \
             mock.patch.object(sender, "create_message", return_value=("accepted", NOTICE)) as send, \
             mock.patch.object(sender, "delivery_outcome", return_value=HANDOFF):
            self.assertEqual(sender.live(current, COMMIT, APP, "test", ledger), "provider_handoff")

        generate.assert_not_called()
        send.assert_called_once_with("test", sender.payload(APP, event["message"], key,
                                                           title=prior_title, url=event["url"]))
        self.assertEqual(ledger.updates[0]["pending"]["events"][0]["title"], prior_title)

    def test_expired_pending_retry_stops_to_avoid_duplicate_send(self):
        old = copy.deepcopy(DATA)
        old["members"][2]["score"] += 2
        old_date = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=26)).isoformat()
        state = self.state(old)
        event, = self.events(*self.event_data())
        state["pending"] = {"digest": sender.digest(DATA), "commit": COMMIT, "app_id": APP,
                            "reservation_version": 1, "created_at": old_date,
                            "events": [{**event, "idempotency_key": str(uuid.uuid4())}]}
        ledger = FakeLedger(state)
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "create_message", side_effect=AssertionError("sent")):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "test", ledger), "delivery_review_required")
        hold, = sender.parse(ledger.record["body"])["delivery_holds"].values()
        self.assertEqual(hold["outcome"], "reservation_outside_safe_scope")


    def test_legacy_checkpoint_migrates_without_historical_send(self):
        state = {"version": 1, "mode": "live", "last_digest": sender.digest(DATA),
                 "last_commit": COMMIT, "pending": None}
        ledger = FakeLedger(state)
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "create_message", side_effect=AssertionError("sent")):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "unused", ledger), "seeded_without_sending")
        self.assertEqual(sender.parse(ledger.record["body"])["version"], 2)

    def test_points_can_be_confirmed_later_without_losing_or_repeating_event(self):
        old, current = self.event_data()
        incomplete = copy.deepcopy(current)
        incomplete["members"][0]["picks"][1]["pointsConfirmed"] = False
        ledger = FakeLedger(self.state(old))
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "create_message", return_value=("accepted", NOTICE)) as send, \
             mock.patch.object(sender, "delivery_outcome", return_value=HANDOFF):
            self.assertEqual(sender.live(incomplete, COMMIT, APP, "unused", ledger), "no_confirmed_new_events")
            send.assert_not_called()
            self.assertEqual(sender.live(current, COMMIT, APP, "unused", ledger), "provider_handoff")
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
                    sender, "onesignal_open", return_value=io.BytesIO(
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
                    sender, "onesignal_open", return_value=io.BytesIO(
                        json.dumps(response).encode("utf-8"))):
                with self.assertRaisesRegex(sender.OneSignalUnknownResponse, "Unexpected OneSignal response"):
                    sender.send(key, packet)
        with mock.patch.object(sender, "onesignal_open", return_value=io.BytesIO(b"fixture non-JSON provider data")):
            with self.assertRaises(sender.OneSignalUnknownResponse) as error:
                sender.send(key, packet)
            self.assertNotIn("fixture", str(error.exception))

    def pending_pair(self):
        state = self.state(DATA)
        state["pending"] = {"digest": sender.digest(DATA), "commit": COMMIT, "app_id": APP,
                            "reservation_version": 1, "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                            "events": [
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
                sender.verify, "same_public_register") as verify, mock.patch.object(sender, "create_message") as send:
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
            verify.assert_not_called()
            send.assert_not_called()

        unrelated = self.pending_pair()
        for event in unrelated["pending"]["events"]:
            event["idempotency_key"] += "-unrelated"
        with mock.patch.object(sender, "HELD_PUSH_KEYS", fingerprints), mock.patch.object(
                sender.verify, "same_public_register", return_value=True), mock.patch.object(
                sender, "create_message", return_value=("accepted", NOTICE)) as send, mock.patch.object(
                sender, "delivery_outcome", return_value=HANDOFF):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", FakeLedger(unrelated)), "provider_handoff")
            self.assertEqual(send.call_count, 2)

    def test_unknown_create_is_held_while_the_other_current_event_can_send(self):
        state = self.pending_pair()
        ledger = FakeLedger(state)
        first, second = state["pending"]["events"]
        def reply(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                if self.packet["idempotency_key"] == first["idempotency_key"]:
                    return io.BytesIO(b'{"id":"malformed"}')
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            return self.provider_view(self.packet)
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "onesignal_open", side_effect=reply) as network):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "delivery_review_required")
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "delivery_review_required")
        self.assertEqual([item.args[0].get_method() for item in network.call_args_list], ["POST", "POST", "GET"])
        state = sender.parse(ledger.record["body"])
        self.assertEqual(state["delivery_holds"][first["event_id"]]["outcome"], "create_unconfirmed")
        self.assertEqual(state["delivery_receipts"][second["event_id"]]["outcome"], "provider_handoff")
        self.assertNotIn(first["event_id"], state["seen_events"])

    def test_no_recipients_is_held_and_later_event_can_proceed_once(self):
        state = self.pending_pair()
        ledger = FakeLedger(state)
        first, second = [event["event_id"] for event in state["pending"]["events"]]
        def reply(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                if self.packet["idempotency_key"] == "fictional-key-0":
                    return io.BytesIO(b'{"id":"","errors":["All included players are not subscribed"]}')
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            return self.provider_view(self.packet)
        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "onesignal_open", side_effect=reply) as network:
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "delivery_review_required")
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "no_change")
            self.assertEqual([item.args[0].get_method() for item in network.call_args_list],
                             ["POST", "POST", "GET"])
        final = sender.parse(ledger.record["body"])
        self.assertNotIn(first, final["seen_events"])
        self.assertIn(second, final["seen_events"])
        self.assertEqual(final["delivery_receipts"][first]["outcome"], "no_recipients")
        self.assertEqual(ledger.reviews, [(first, "no_recipients")])
        self.assertIsNone(final["pending"])

    def later_publication(self):
        old, first = self.event_data()
        pick = old["members"][3]["picks"][1]
        pick.update(name="Second Fictional Person", born="1980-06-01", pick=2, counted=False,
                    dateOfPassing=None, needsReview=False, marker=None)
        for field in ("actualDeathDate", "actualDeathSource", "actualDeathAt", "actualDeathTimeSource",
                      "dateSource", "allocationDecision"):
            pick.pop(field, None)
        first["members"][3]["picks"][1] = copy.deepcopy(pick)
        later = copy.deepcopy(first)
        later["members"][3]["picks"][1].update(
            counted=True, points=54, dateOfPassing=later["asOf"], actualDeathDate=later["asOf"],
            actualDeathSource={"sourceUrl": "https://example.com/second", "sourceLabel": "Family",
                               "verifiedOn": later["asOf"],
                               "evidenceUrls": ["https://example.com/second", "https://news.example.net/second"]})
        later["members"][3]["score"] += 54
        self.assertEqual(len(self.events(old, later)), 2)
        return old, first, later

    def test_older_receipt_cannot_block_a_later_published_passing(self):
        old, first, later = self.later_publication()
        old_event, = self.events(old, first)
        _, new_event = self.events(old, later)
        for case in ("get_timeout", "overdue", "expired", "uncertain_create"):
            with self.subTest(case=case):
                ledger = FakeLedger(self.state(old))
                pending = {**old_event, "idempotency_key": str(uuid.uuid4()), "create_run": "123"}
                if case != "uncertain_create":
                    pending.update(provider_ref=sender.message_digest(NOTICE), create_outcome="accepted")
                state = self.state(old)
                state["pending"] = {"app_id": APP, "digest": sender.digest(first), "commit": COMMIT,
                                    "created_at": (dt.datetime.now(dt.timezone.utc) -
                                                   dt.timedelta(days=26 if case == "expired" else 1)).isoformat(),
                                    "events": [pending]}
                ledger = FakeLedger(state)
                fresh_id = "c1c1c1c1-bbbb-4ccc-8ddd-eeeeeeeeeeee"
                def network(request, **_):
                    target = request.full_url
                    if request.get_method() == "POST":
                        self.assertEqual(json.loads(request.data)["headings"]["en"], new_event["title"])
                        return io.BytesIO(json.dumps({"id": fresh_id}).encode())
                    if target.startswith(sender.BASE + "?"):
                        if case == "get_timeout":
                            raise TimeoutError("fixture older report is temporarily unavailable")
                        self.assertEqual(case, "overdue")
                        return io.BytesIO(json.dumps({"notifications": [{"id": NOTICE, "app_id": APP}]}).encode())
                    if f"/{NOTICE}?app_id=" in target:
                        self.assertEqual(case, "overdue")
                        packet = sender.payload(APP, old_event["message"], "fixture", title=old_event["title"],
                                                url=old_event["url"])
                        return self.provider_view(packet, remaining=1, completed_at=None)
                    self.assertIn(f"/{fresh_id}?app_id=", target)
                    packet = sender.payload(APP, new_event["message"], "fixture", title=new_event["title"],
                                            url=new_event["url"])
                    return self.provider_view(packet, id=fresh_id)
                with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
                      mock.patch.object(sender, "historical", return_value=old),
                      mock.patch.object(sender, "onesignal_open", side_effect=network) as provider):
                    self.assertEqual(sender.live(later, COMMIT, APP, "fixture", ledger), "provider_handoff")
                calls = [item.args[0].get_method() for item in provider.call_args_list]
                recovery_reads = {"get_timeout": ["GET"], "overdue": ["GET", "GET"]}.get(case, [])
                self.assertEqual(calls, ["POST", "GET", *recovery_reads])
                settled = sender.parse(ledger.record["body"])
                self.assertIsNone(settled["pending"])
                self.assertIn(new_event["event_id"], settled["seen_events"])
                self.assertNotIn(old_event["event_id"], settled["seen_events"])
                expected = {"get_timeout": "provider_report_unavailable", "overdue": "provider_report_overdue",
                            "expired": "provider_report_expired", "uncertain_create": "create_unconfirmed"}[case]
                hold = settled["delivery_holds"][old_event["event_id"]]
                self.assertEqual(hold["outcome"], expected)
                self.assertEqual(hold["event"]["idempotency_key"], pending["idempotency_key"])
                self.assertEqual(ledger.reviews, [(old_event["event_id"], expected)])

    def test_superseded_unused_reservation_is_re_evaluated_on_current_publication(self):
        old, first, later = self.later_publication()
        first_event, = self.events(old, first)
        state = self.state(old)
        unused_key = str(uuid.uuid4())
        state["pending"] = {"digest": sender.digest(first), "commit": COMMIT, "app_id": APP,
                            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "reservation_version": 1,
                            "events": [{**first_event, "idempotency_key": unused_key}]}
        ledger = FakeLedger(state)
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "historical", return_value=old),
              mock.patch.object(sender, "create_message", side_effect=[("accepted", NOTICE),
                  ("accepted", "c1c1c1c1-bbbb-4ccc-8ddd-eeeeeeeeeeee")]) as create,
              mock.patch.object(sender, "delivery_outcome", return_value=HANDOFF)):
            self.assertEqual(sender.live(later, COMMIT, APP, "fixture", ledger), "provider_handoff")
        self.assertEqual(create.call_count, 2)
        self.assertNotIn(unused_key, [call.args[1]["idempotency_key"] for call in create.call_args_list])
        self.assertEqual(sender.parse(ledger.record["body"])["delivery_holds"], {})

    def test_failed_get_original_message_reopens_get_only_on_changed_register(self):
        old, new = self.event_data()
        ledger = FakeLedger(self.state(old))
        def create(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            raise TimeoutError("fictional provider outage")

        with mock.patch.object(sender.verify, "same_public_register", return_value=True), \
             mock.patch.object(sender, "historical", return_value=old), \
             mock.patch.object(sender, "onesignal_open", side_effect=create) as network:
            self.assertEqual(sender.live(new, COMMIT, APP, "fixture", ledger), "delivery_review_required")
        self.assertEqual([item.args[0].get_method() for item in network.call_args_list], ["POST", "GET"])

        recorded = sender.parse(ledger.record["body"])
        event_id, = recorded["delivery_holds"]
        self.assertEqual(recorded["delivery_holds"][event_id]["event"]["provider_ref"], sender.message_digest(NOTICE))
        self.assertNotIn(NOTICE, ledger.record["body"])
        reopened = FakeLedger(recorded)
        changed = copy.deepcopy(new)
        changed["members"][0]["score"] += 1
        listing = {"notifications": [{"id": NOTICE, "app_id": APP}]}
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "historical", return_value=old),
              mock.patch.object(sender, "onesignal_open", side_effect=[
                  io.BytesIO(json.dumps(listing).encode()),
                  self.provider_view(self.packet, successful=2, failed=1)]) as network):
            self.assertEqual(sender.live(changed, COMMIT, APP, "fixture", reopened), "held_receipts_reconciled")
        self.assertEqual([item.args[0].get_method() for item in network.call_args_list], ["GET", "GET"])
        final = sender.parse(reopened.record["body"])
        self.assertEqual(final["delivery_receipts"][event_id]["outcome"], "partial_handoff")
        self.assertEqual(final["delivery_holds"], {})
        self.assertEqual(final["last_digest"], sender.digest(new))
        self.assertNotIn(NOTICE, reopened.record["body"])

    def test_missing_or_misbound_active_receipt_never_reposts(self):
        state = self.pending_pair()
        event = state["pending"]["events"][0]
        state["pending"]["events"] = [event]
        event.update(provider_ref=sender.message_digest(NOTICE), create_outcome="accepted", create_run="123")
        for collection in ([], [{"id": NOTICE, "app_id": "somewhere-else"}]):
            with self.subTest(collection=collection), mock.patch.object(
                    sender, "onesignal_open", return_value=io.BytesIO(json.dumps({"notifications": collection}).encode())) as network:
                ledger = FakeLedger(state)
                self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "delivery_review_required")
                self.assertEqual(network.call_args.args[0].get_method(), "GET")
                hold, = sender.parse(ledger.record["body"])["delivery_holds"].values()
                self.assertEqual(hold["outcome"], "provider_report_unavailable")
        packet = sender.payload(APP, event["message"], event["idempotency_key"], title=event["title"])
        with mock.patch.object(sender, "onesignal_open", return_value=self.provider_view(packet, url="https://example.net/other")):
            with self.assertRaises(sender.OneSignalUnknownResponse):
                sender.delivery_outcome("fixture", packet, NOTICE, "accepted")

    def test_check_entrypoint_persists_partial_handoff_without_replaying(self):
        import os
        import sys
        old, new = self.event_data()
        ledger = FakeLedger(self.state(old))
        def reply(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            return self.provider_view(self.packet, successful=2, failed=1)
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "data").mkdir()
            (root / "data" / "celebration.json").write_text(json.dumps(new), encoding="utf-8")
            (root / "data" / "celebration-confirmations.json").write_text("[]", encoding="utf-8")
            (root / "data" / "col-push-config.json").write_text(json.dumps({
                "schemaVersion": 1, "mode": "public", "oneSignalAppId": APP,
                "audience": "any_visitor_who_opts_in", "source": "celebration_of_life_only"}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"COL_PUSH_DELIVERY_MODE": "live", "COL_PUSH_LIVE_APPROVED": "true",
                    "COL_PUSH_ONESIGNAL_API_KEY": "test-only", "GITHUB_RUN_ID": "123"}, clear=True), \
                 mock.patch.object(sys, "argv", ["col-push-delivery.py", "--action", "check"]), \
                 mock.patch.object(sys, "stdout", io.StringIO()) as log, mock.patch.object(sender, "ROOT", root), \
                 mock.patch.object(sender, "Ledger", return_value=ledger), \
                 mock.patch.object(sender.subprocess, "check_output", return_value=COMMIT), \
                 mock.patch.object(sender.verify, "same_public_register", return_value=True), \
                 mock.patch.object(sender, "historical", return_value=old), \
                 mock.patch.object(sender, "onesignal_open", side_effect=reply) as network:
                self.assertEqual(sender.main(), 0)
                self.assertEqual(sender.main(), 0)
                self.assertEqual(log.getvalue().splitlines(),
                                 ["CoL push result: delivery_review_required", "CoL push result: no_change"])
        self.assertEqual([item.args[0].get_method() for item in network.call_args_list], ["POST", "GET"])
        event, = self.events(old, new)
        self.assertEqual(ledger.reviews, [(event["event_id"], "partial_handoff")])
        self.assertEqual(sender.parse(ledger.record["body"])["delivery_receipts"][event["event_id"]]["create_run"], "123")

    def test_queued_provider_receipt_does_not_close_the_event(self):
        old, new = self.event_data()
        ledger = FakeLedger(self.state(old))
        def reply(request, **_):
            if request.get_method() == "POST":
                self.packet = json.loads(request.data)
                return io.BytesIO(json.dumps({"id": NOTICE}).encode())
            return self.provider_view(self.packet, remaining=3, completed_at=None)
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "historical", return_value=old),
              mock.patch.object(sender, "onesignal_open", side_effect=reply)):
            self.assertEqual(sender.live(new, COMMIT, APP, "fixture", ledger), "provider_receipt_pending")
        state = sender.parse(ledger.record["body"])
        self.assertEqual(state["delivery_receipts"], {})
        self.assertIsNone(state["pending"])
        hold, = state["delivery_holds"].values()
        self.assertEqual(hold["event"]["provider_ref"], sender.message_digest(NOTICE))
        self.assertEqual(ledger.reviews, [])

    def test_pending_first_report_does_not_strand_second_event_if_register_changes(self):
        state = self.pending_pair()
        ledger = FakeLedger(state)
        first, second = state["pending"]["events"]
        second_id = "c1c1c1c1-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        first_packet = sender.payload(APP, first["message"], first["idempotency_key"], title=first["title"])
        second_packet = sender.payload(APP, second["message"], second["idempotency_key"], title=second["title"])
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "onesignal_open", side_effect=[
                  io.BytesIO(json.dumps({"id": NOTICE}).encode()),
                  self.provider_view(first_packet, remaining=1, completed_at=None),
                  io.BytesIO(json.dumps({"id": second_id}).encode()),
                  self.provider_view(second_packet, id=second_id)]) as network):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "provider_receipt_pending")
        self.assertEqual([call.args[0].get_method() for call in network.call_args_list],
                         ["POST", "GET", "POST", "GET"])
        saved = sender.parse(ledger.record["body"])
        self.assertEqual(saved["delivery_receipts"][second["event_id"]]["outcome"], "provider_handoff")
        reopened = FakeLedger(saved)
        changed = copy.deepcopy(DATA)
        changed["members"][0]["score"] += 1
        listing = io.BytesIO(json.dumps({"notifications": [{"id": NOTICE, "app_id": APP}]}).encode())
        with (mock.patch.object(sender.verify, "same_public_register", return_value=True),
              mock.patch.object(sender, "historical", return_value=DATA),
              mock.patch.object(sender, "onesignal_open", side_effect=[
                  listing, self.provider_view(first_packet)]) as network):
            self.assertEqual(sender.live(changed, COMMIT, APP, "fixture", reopened), "held_receipts_reconciled")
        self.assertEqual([call.args[0].get_method() for call in network.call_args_list], ["GET", "GET"])
        self.assertIsNone(sender.parse(reopened.record["body"])["pending"])

    def test_review_notice_reconciles_accepted_comment_without_posting_again(self):
        ledger = sender.Ledger("example/fixture", "not-a-real-secret")
        event = "fictional:1980-01-01"
        receipt = {"outcome": "partial_handoff", "create_run": "123"}
        public_issue = {"number": 45, "title": sender.REVIEW_TITLE, "state": "open", "body": "Existing review issue"}
        comments = []
        mutations = []
        def github(url, token, data=None, method="GET"):
            if method == "POST":
                self.assertIn("/actions/runs/123", data["body"])
                comments.append(data)
                mutations.append(data)
                raise TimeoutError("fictional lost notice acknowledgement")
            return comments if "/comments?" in url else [public_issue]
        with mock.patch.object(sender, "api", side_effect=github):
            with self.assertRaises(TimeoutError):
                ledger.report_delivery(event, receipt)
            self.assertEqual(ledger.report_delivery(event, receipt), 45)
        self.assertEqual(len(mutations), 1)

    def test_review_issue_outage_does_not_block_unrelated_eligible_alert(self):
        old, new = self.event_data()
        state = self.state(old)
        state["delivery_receipts"] = {"unrelated:1981-01-01": {"outcome": "no_recipients", "create_run": "456"}}
        for outage in (TimeoutError("fictional issue unavailable"), IncompleteRead(b"partial")):
            with self.subTest(outage=type(outage).__name__):
                ledger = FakeLedger(state)
                with (mock.patch.object(ledger, "report_delivery", side_effect=outage),
                      mock.patch.object(sender.sys, "stderr", io.StringIO()),
                      mock.patch.object(sender.verify, "same_public_register", return_value=True),
                      mock.patch.object(sender, "historical", return_value=old),
                      mock.patch.object(sender, "create_message", return_value=("accepted", NOTICE)) as create,
                      mock.patch.object(sender, "delivery_outcome", return_value=HANDOFF)):
                    self.assertEqual(sender.live(new, COMMIT, APP, "fixture", ledger), "provider_handoff")
                    self.assertEqual(sender.live(new, COMMIT, APP, "fixture", ledger), "review_notice_pending")
                create.assert_called_once()
                receipts = sender.parse(ledger.record["body"])["delivery_receipts"]
                self.assertNotIn("review_issue", receipts["unrelated:1981-01-01"])

    def test_provider_opener_refuses_off_origin_redirects(self):
        handler, = [item for item in sender.onesignal_open.__self__.handlers
                    if isinstance(item, sender.HTTPRedirectHandler)]
        request = sender.Request(sender.BASE, headers={"Authorization": "Key fictional-only"})
        with self.assertRaises(sender.OneSignalUnknownResponse):
            handler.redirect_request(request, None, 302, "Found", {}, "https://example.invalid/redirect")

    def test_completed_reissue_archive_never_replays_and_later_event_stays_eligible(self):
        state = self.pending_pair()
        original = state["pending"]
        for event in original["events"]:
            event["result"] = "no_recipients"
        identities = tuple(event["event_id"] for event in original["events"])
        state.update(pending=None, seen_events=list(identities))
        state[sender.HELD_REISSUE] = {
            "original": original,
            "events": [{"event_id": event_id, "message_id": str(uuid.uuid4()),
                        "create_outcome": "accepted", "result": "accepted",
                        "create_run": "123", "result_run": "123"} for event_id in identities],
        }
        ledger = FakeLedger(state, number=18)
        changed = copy.deepcopy(DATA)
        changed["members"][0]["score"] += 1
        later = {"event_id": "fictional-later", "title": "Later fictional alert",
                 "message": "Fictional points", "url": sender.LINK}

        with mock.patch.object(sender, "HELD_REISSUE_ORDER", identities), mock.patch.object(
                sender.verify, "same_public_register", return_value=True), mock.patch.object(
                sender, "historical", return_value=DATA) as historical, mock.patch.object(
                sender, "event_notifications", side_effect=[[], [later]]) as candidates, mock.patch.object(
                sender, "create_message", return_value=("accepted", NOTICE)) as send, mock.patch.object(
                sender, "delivery_outcome", return_value=HANDOFF):
            self.assertEqual(sender.live(DATA, COMMIT, APP, "fixture", ledger), "no_change")
            # A changed register still uses the permanent event set.
            self.assertEqual(sender.live(changed, COMMIT, APP, "fixture", ledger), "no_confirmed_new_events")
            self.assertEqual(candidates.call_args.args[2], set(identities))
            self.assertEqual(ledger.updates, [])
            send.assert_not_called()
            self.assertEqual(sender.live(changed, COMMIT, APP, "fixture", ledger), "provider_handoff")
            historical.assert_called_with(state["last_commit"])
            send.assert_called_once()
            self.assertEqual(send.call_args.args[1]["headings"]["en"], later["title"])

            for damage in ("receipt", "dedup"):
                with self.subTest(damage=damage):
                    held = copy.deepcopy(state)
                    if damage == "receipt":
                        held[sender.HELD_REISSUE]["events"][1].pop("message_id")
                    else:
                        held["seen_events"].pop()
                    snapshot = FakeLedger(held, number=18)
                    self.assertEqual(sender.live(changed, COMMIT, APP, "fixture", snapshot),
                                     "pending_held_for_review")
                    self.assertEqual(snapshot.updates, [])
            send.assert_called_once()

        final = sender.parse(ledger.record["body"])
        self.assertEqual(final[sender.HELD_REISSUE], state[sender.HELD_REISSUE])
        self.assertEqual(final["last_commit"], state["last_commit"])
        self.assertEqual(set(final["seen_events"]), {*identities, later["event_id"]})

    def test_retired_reissue_action_rejects_before_any_io(self):
        import sys
        with mock.patch.object(sys, "argv", ["col-push-delivery.py", "--action", "reissue-held-378"]), \
             mock.patch.object(sys, "stderr", io.StringIO()), mock.patch.object(sender, "Ledger") as ledger, \
             mock.patch.object(sender, "onesignal_open") as network:
            with self.assertRaisesRegex(SystemExit, "2"):
                sender.main()
            ledger.assert_not_called()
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

