import copy
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

MODULE = pathlib.Path(__file__).parents[1] / "scripts" / "gmktec-col-monitor.py"
SPEC = importlib.util.spec_from_file_location("gmktec_monitor", MODULE)
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)

NOW = datetime(2026, 12, 2, 4, 40, tzinfo=timezone.utc)
A, B = "a" * 64, "b" * 64


def workbook():
    return {"spreadsheetId": m.monitor.DEFAULT_SHEET_ID,
            "sheets": [{"properties": {"sheetId": 1, "title": "fixture"},
                        "data": [{"rowData": [{"values": [
                            {"userEnteredValue": {"formulaValue": "=TODAY()"},
                             "effectiveValue": {"numberValue": 123}},
                            {"userEnteredValue": {"numberValue": 0}}]}]}]}]}


class FakeAPI:
    def __init__(self):
        self.active = True
        self.history = []
        self.sent = []
        self.fail = False
        self.jobless = True
        self.direct_run_reads = []
        self.direct_run_override = None

    def enabled(self):
        return self.active

    def runs(self):
        return self.history

    def run(self, run_id):
        self.direct_run_reads.append(run_id)
        return dict(self.direct_run_override or m.UNQUEUED_RUN)

    def run_has_no_jobs(self, run_id):
        assert run_id == m.UNQUEUED_RUN["id"]
        return self.jobless

    def dispatch(self, request):
        self.sent.append(request)
        if self.fail:
            raise TimeoutError()
        return 100

    def record(self, request=None, status="completed", conclusion="success", age=5):
        self.history = [{"id": 100, "event": "workflow_dispatch" if request else "schedule",
                         "display_title": f"CoL GMKtec {request}" if request else "ordinary",
                         "status": status, "conclusion": conclusion,
                         "created_at": (NOW - timedelta(minutes=age)).isoformat()}]


class ProbeTests(unittest.TestCase):
    def test_formula_and_literal_edits_detected_but_not_recalc(self):
        raw = workbook()
        old = m.fingerprint(raw)
        cells = raw["sheets"][0]["data"][0]["rowData"][0]["values"]
        cells[0]["effectiveValue"]["numberValue"] = 124
        self.assertEqual(old, m.fingerprint(raw))
        cells[0]["userEnteredValue"]["formulaValue"] = "=A1"
        self.assertNotEqual(old, m.fingerprint(raw))
        cells[0]["userEnteredValue"]["formulaValue"] = "=TODAY()"
        cells[1]["userEnteredValue"]["numberValue"] = 1
        self.assertNotEqual(old, m.fingerprint(raw))

    def test_wrong_source_and_duplicate_tabs_fail(self):
        raw = workbook()
        raw["sheets"].append(copy.deepcopy(raw["sheets"][0]))
        with self.assertRaises(ValueError):
            m.fingerprint(raw)
        raw = workbook()
        raw["spreadsheetId"] = "wrong"
        with self.assertRaises(ValueError):
            m.fingerprint(raw)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.state = m.new_state()
        self.saved = []

    def tick(self, digest=A, now=NOW):
        return m.tick(self.api, lambda: digest, self.state,
                      lambda s: self.saved.append(copy.deepcopy(s)), now)

    def test_first_observation_and_known_receipt(self):
        self.assertEqual("dispatched", self.tick())
        self.assertIsNone(self.saved[0]["pending"]["runId"])
        request = self.api.sent[0]
        self.api.record(request)
        self.assertEqual("unchanged", self.tick())
        self.assertEqual(A, self.state["lastRequestedFingerprint"])
        self.assertEqual(1, len(self.api.sent))

    def test_change_and_hourly_reconciliation(self):
        self.state["lastRequestedFingerprint"] = A
        self.api.record(age=5)
        self.assertEqual("unchanged", self.tick())
        self.assertEqual("dispatched", self.tick(B))
        self.state["pending"] = None
        self.api.record(age=60)
        self.assertEqual("dispatched", self.tick())

    def test_hourly_slot_counts_native_dispatch_time(self):
        self.state["lastRequestedFingerprint"] = A
        for delay in (3, 179):
            with self.subTest(delay=delay):
                self.api.record("1" * 32)
                self.api.history[0]["created_at"] = (NOW + timedelta(seconds=delay)).isoformat()
                self.assertEqual("unchanged", self.tick(now=NOW + timedelta(minutes=50)))
                self.assertEqual("dispatched", self.tick(now=NOW + timedelta(minutes=60)))
                self.state["pending"] = None
        self.assertEqual(2, len(self.api.sent))

    def test_newer_cron_run_retains_its_own_hourly_deadline(self):
        self.state["lastRequestedFingerprint"] = A
        self.api.record("1" * 32, age=65)
        native = self.api.history[0]
        self.api.record(age=59)
        self.api.history.append(native)
        self.assertEqual("unchanged", self.tick())
        self.assertFalse(self.api.sent)
        self.assertEqual("dispatched", self.tick(now=NOW + timedelta(minutes=1)))

    def test_pause_and_active_run(self):
        self.api.active = False
        self.assertEqual("paused", self.tick())
        self.api.active = True
        self.api.record(status="queued")
        self.assertEqual("in-progress", self.tick())
        self.assertFalse(self.api.sent)

    def test_stale_hosted_run_is_visible_and_preserves_pending_intent(self):
        for match in (False, True):
            with self.subTest(match=match):
                request = "1" * 32
                self.state["pending"] = ({"request": request, "runId": 100, "fingerprint": A,
                    "at": (NOW - timedelta(minutes=30)).isoformat()} if match else None)
                self.api.record(request if match else None, status="queued", age=30)
                before = copy.deepcopy(self.state)
                with self.assertRaises(m.MonitorHealthError) as reported:
                    self.tick()
                self.assertEqual(23, reported.exception.code)
                self.assertEqual(before, self.state)
                self.assertEqual([], self.saved)
        self.assertEqual([], self.api.sent)

    def unqueued_fixture(self, include_run=True):
        now = m.instant("2026-12-16T20:30:00Z")
        run = dict(m.UNQUEUED_RUN)
        self.state["lastRequestedFingerprint"] = A
        self.state["pending"] = {"request": "1" * 32, "runId": run["id"],
            "fingerprint": B, "at": "2026-12-07T19:15:10.123456Z"}
        self.api.record(age=5)
        self.api.history[0]["created_at"] = (now - timedelta(minutes=5)).isoformat()
        if include_run:
            self.api.history.append(run)
        return now, run

    def test_exact_untouched_run_does_not_consume_pending_observation(self):
        for listed in (True, False):
            with self.subTest(listed=listed):
                now, run = self.unqueued_fixture(include_run=listed)
                self.assertEqual("unchanged", self.tick(now=now))
                self.assertEqual({"version": 1, "lastRequestedFingerprint": A, "pending": None},
                                 self.saved[-1])
                self.assertEqual([], self.api.sent)
        self.assertEqual([run["id"], run["id"]], self.api.direct_run_reads)
        self.assertEqual("dispatched", self.tick(B, now=now + timedelta(minutes=10)))
        self.assertEqual(1, len(self.api.sent))
        self.assertNotEqual("1" * 32, self.api.sent[0])

    def test_drifted_run_or_pending_remains_held(self):
        for changed in ("jobs", "status", "updated_at", "direct", "time", "id"):
            with self.subTest(changed=changed):
                now, run = self.unqueued_fixture()
                self.api.jobless = changed != "jobs"
                self.api.direct_run_override = None
                if changed == "status":
                    run["status"] = "in_progress"
                elif changed == "updated_at":
                    run["updated_at"] = now.isoformat()
                elif changed == "direct":
                    self.api.direct_run_override = {**run, "status": "in_progress"}
                elif changed == "time":
                    self.state["pending"]["at"] = "2026-12-07T19:14:15Z"
                elif changed == "id":
                    self.state["pending"]["runId"] = run["id"] + 1
                before = copy.deepcopy(self.state)
                with self.assertRaises(m.MonitorHealthError):
                    self.tick(now=now)
                self.assertEqual(before, self.state)
                self.assertEqual([], self.saved)
                self.assertEqual([], self.api.sent)

    def test_unqueued_jobs_read_failure_preserves_pending(self):
        now, _ = self.unqueued_fixture()
        before = copy.deepcopy(self.state)

        def fail_read(_):
            raise RuntimeError("fictional provider details")

        self.api.run_has_no_jobs = fail_read
        with self.assertRaises(m.MonitorHealthError) as reported:
            self.tick(now=now)
        self.assertEqual(21, reported.exception.code)
        self.assertEqual("Unqueued run read failed", str(reported.exception))
        self.assertEqual(before, self.state)
        self.assertEqual([], self.saved)
        self.assertEqual([], self.api.sent)

    def test_github_read_failure_is_redacted_and_does_not_dispatch(self):
        def fail_read():
            raise RuntimeError("fictional provider details")

        self.api.runs = fail_read
        with self.assertRaises(m.MonitorHealthError) as reported:
            self.tick()
        self.assertEqual(21, reported.exception.code)
        self.assertEqual("GitHub read failed", str(reported.exception))
        self.assertEqual([], self.api.sent)
        self.assertEqual([], self.saved)

    @unittest.skipUnless(os.name == "nt", "Windows task entry point")
    def test_real_scheduler_entry_exit_carries_stale_run_code(self):
        self.api.record(status="queued", age=30)
        with tempfile.TemporaryDirectory() as directory:
            state_path = pathlib.Path(directory) / "monitor.json"
            with patch.object(m, "GitHub", return_value=self.api), \
                    patch.object(sys, "argv", ["gmktec-col-monitor.py", "--state", str(state_path)]), \
                    patch.dict(os.environ, {"STAMMTISCH_COL_DISPATCH_TOKEN": "fixture-only"}), \
                    patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaises(SystemExit) as reported:
                    m.main()
            self.assertEqual(23, reported.exception.code)
            self.assertEqual("CoL scheduler requires attention (code 23)\n", stderr.getvalue())
            self.assertFalse(state_path.exists())
        self.assertEqual([], self.api.sent)

    def test_uncertain_dispatch_never_replays_and_can_recover(self):
        self.api.fail = True
        with self.assertRaises(TimeoutError):
            self.tick()
        self.assertEqual("awaiting-receipt", self.tick())
        with self.assertRaises(m.MonitorHealthError) as reported:
            self.tick(now=NOW + timedelta(minutes=21))
        self.assertEqual(22, reported.exception.code)
        self.assertEqual(1, len(self.api.sent))
        self.api.record(self.api.sent[0])
        self.assertEqual("unchanged", self.tick())

    def test_failed_attempt_waits_for_hourly_retry(self):
        self.tick()
        self.api.record(self.api.sent[0], conclusion="failure")
        self.assertEqual("unchanged", self.tick())
        self.assertEqual("dispatched", self.tick(now=NOW + timedelta(minutes=60)))

    def test_due_reconciliation_survives_local_source_failure(self):
        self.state["lastRequestedFingerprint"] = A
        self.api.record(age=60)

        def failed_source():
            raise TimeoutError()

        self.assertEqual("reconciliation-dispatched-probe-failed",
                         m.tick(self.api, failed_source, self.state,
                                lambda s: self.saved.append(copy.deepcopy(s)), NOW))
        self.assertIsNone(self.state["pending"]["fingerprint"])
        self.api.record(self.api.sent[0])
        self.assertEqual("unchanged", self.tick())
        self.assertEqual(A, self.state["lastRequestedFingerprint"])
        self.assertEqual(1, len(self.api.sent))
        with self.assertRaises(TimeoutError):
            m.tick(self.api, failed_source, self.state,
                   lambda s: self.saved.append(copy.deepcopy(s)), NOW)
        self.assertEqual(1, len(self.api.sent))

    def test_skipped_attempt_does_not_consume_observation(self):
        self.tick()
        self.api.record(self.api.sent[0], conclusion="skipped")
        self.assertEqual("dispatched", self.tick())
        self.assertIsNone(self.state["lastRequestedFingerprint"])


if __name__ == "__main__":
    unittest.main()
