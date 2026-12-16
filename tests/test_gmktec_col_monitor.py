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
        self.checked_fallback = []
        self.fallback_verified = False

    def enabled(self):
        return self.active

    def runs(self):
        return self.history

    def run(self, run_id):
        self.direct_run_reads.append(run_id)
        return dict(self.direct_run_override or m.UNQUEUED_RUN)

    def run_has_no_jobs(self, run_id):
        return self.jobless

    def reconciled(self, run_id):
        self.checked_fallback.append(run_id)
        return self.fallback_verified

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
        self.recovery_saved = []
        self.recovery = m.Recovery(m.new_recovery(),
                                   lambda s: self.recovery_saved.append(copy.deepcopy(s)))

    def tick(self, digest=A, now=NOW):
        return m.tick(self.api, lambda: digest, self.state,
                      lambda s: self.saved.append(copy.deepcopy(s)), now, self.recovery)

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
                    self.state["pending"]["at"] = "2026-12-07T19:15:17Z"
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
        self.assertEqual("Stalled run read failed", str(reported.exception))
        self.assertEqual(before, self.state)
        self.assertEqual([], self.saved)
        self.assertEqual([], self.api.sent)

    def stalled_fixture(self, run_id=8123, *, bound=True):
        dispatch = NOW - timedelta(minutes=25)
        at = (dispatch + timedelta(seconds=4)).isoformat()
        request = "c" * 32
        run = {**m.UNQUEUED_RUN, "id": run_id, "check_suite_id": run_id + 1,
               "created_at": at, "updated_at": at, "run_started_at": at, "head_sha": "a" * 40,
               "display_title": "Celebration sheet monitor" if bound else f"CoL GMKtec {request}"}
        self.api.record(age=5)
        self.api.history.append(run)
        self.api.direct_run_override = run
        self.state["pending"] = {"request": request, "fingerprint": B, "at": dispatch.isoformat(),
                                 "runId": run_id if bound else None}
        self.state["lastRequestedFingerprint"] = A
        return run

    def operation(self, digest, emitted, now=NOW):
        return m.run_observation(self.api, lambda: digest, self.state,
                                 lambda s: self.saved.append(copy.deepcopy(s)),
                                 now, self.recovery, alert=emitted.append)

    def test_next_ghost_run_recovers_without_replaying_and_keeps_observing(self):
        run = self.stalled_fixture()
        pending = copy.deepcopy(self.state["pending"])
        emitted = []
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)
        self.assertEqual(B, self.recovery.data["observation"])
        self.assertEqual(pending, self.state["pending"])
        self.assertEqual([], self.saved)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "monitor-recovery.json"
            m.save_state(path, self.recovery.data)
            self.recovery = m.Recovery(m.load_recovery(path), lambda state: m.save_state(path, state))
            self.assertEqual("hold-already-reported", self.operation("d" * 64, emitted))
            self.assertEqual("d" * 64, m.load_recovery(path)["observation"])
            self.assertEqual([23], emitted)
            self.assertEqual([], self.api.sent)
            # The administrator recorded the exact GitHub never-queued proof.
            self.recovery.update(retired={**self.recovery.data["retired"], str(run["id"]): run})
            self.recovery = m.Recovery(m.load_recovery(path), self.recovery.save)
            self.assertEqual("dispatched", self.operation("d" * 64, emitted))
        self.assertEqual(A, self.saved[0]["lastRequestedFingerprint"])
        self.assertIsNone(self.saved[0]["pending"])
        self.assertEqual(run, self.recovery.data["retired"][str(run["id"])])
        new_request = self.api.sent[0]
        self.assertNotEqual(pending["request"], new_request)
        self.assertEqual(1, len(self.api.sent))
        self.recovery = m.Recovery(copy.deepcopy(self.recovery.data),
                                   lambda s: self.recovery_saved.append(copy.deepcopy(s)))
        self.api.record(new_request)
        self.api.history.append(run)
        self.assertEqual("unchanged", self.operation("d" * 64, emitted))
        self.assertEqual([new_request], self.api.sent)

    def test_recovery_requires_terminal_zero_job_receipt(self):
        run = self.stalled_fixture(9141, bound=False)
        with self.assertRaises(m.MonitorHealthError):
            self.tick()
        self.assertIsNone(self.state["pending"]["runId"])
        run.update(status="completed", conclusion="cancelled")
        self.api.jobless = False
        with self.assertRaises(m.MonitorHealthError):
            self.tick()
        self.assertIsNotNone(self.state["pending"])
        self.assertEqual([], self.api.sent)
        self.api.jobless = True
        self.assertEqual("unchanged", self.tick())
        self.assertEqual(A, self.state["lastRequestedFingerprint"])
        self.assertIsNone(self.state["pending"])
        self.assertEqual([], self.api.sent)

    def test_hosted_fallback_proves_public_reconciliation_without_clearing_intent(self):
        self.stalled_fixture(9150)
        pending = copy.deepcopy(self.state["pending"])
        self.api.jobless = False
        self.api.fallback_verified = True
        emitted = []
        with patch.object(sys, "stdout", new_callable=io.StringIO):
            with self.assertRaises(m.MonitorHealthError):
                self.operation(B, emitted)
            self.assertEqual("hold-already-reported", self.operation(A, emitted))
        self.assertEqual([100], self.api.checked_fallback)
        self.assertEqual(100, self.recovery.data["fallbackRunId"])
        self.assertEqual(A, self.recovery.data["observation"])
        self.assertEqual(pending, self.state["pending"])
        self.assertEqual([], self.api.sent)

    def test_named_terminal_run_can_age_out_of_list_without_trapping_intent(self):
        run = self.stalled_fixture(9154)
        run.update(status="completed", conclusion="success", display_title=f'CoL GMKtec {"c" * 32}')
        self.api.history = []
        self.assertEqual("unchanged", self.tick(B))
        self.assertEqual(B, self.state["lastRequestedFingerprint"])
        self.assertIsNone(self.state["pending"])
        self.assertEqual([run["id"]], self.api.direct_run_reads)
        self.assertEqual([], self.api.sent)

    def test_stalled_named_listing_must_match_the_current_direct_run(self):
        run = self.stalled_fixture(9155, bound=False)
        run.update(status="completed", conclusion="success")
        self.api.direct_run_override = {**run, "status": "in_progress", "conclusion": None}
        before = copy.deepcopy(self.state)
        with self.assertRaises(m.MonitorHealthError):
            self.tick(B)
        self.assertEqual(before, self.state)
        self.assertEqual([], self.api.sent)

    def test_exact_recovery_accepts_creation_delayed_by_pre_dispatch_reads(self):
        run = self.stalled_fixture(9156, bound=False)
        created_at = (m.instant(self.state["pending"]["at"]) + timedelta(seconds=61)).isoformat()
        run.update(status="completed", conclusion="cancelled", created_at=created_at)
        self.assertEqual("unchanged", self.tick(A))
        self.assertEqual(A, self.state["lastRequestedFingerprint"])
        self.assertIsNone(self.state["pending"])
        self.assertEqual([], self.api.sent)

    def test_generic_terminal_run_requires_returned_id_and_qualified_hosted_job(self):
        run = self.stalled_fixture(9157)
        run.update(status="completed", conclusion="success")
        before = copy.deepcopy(self.state)
        with self.assertRaises(m.MonitorHealthError):
            self.tick(B)
        self.assertEqual(before, self.state)
        self.api.fallback_verified = True
        self.assertEqual("unchanged", self.tick(B))
        self.assertEqual(B, self.state["lastRequestedFingerprint"])
        self.assertEqual([run["id"], 100, run["id"]], self.api.checked_fallback)
        self.assertEqual([], self.api.sent)

    def test_separate_unrelated_stalled_runs_have_distinct_alerts(self):
        self.api.record(status="queued", age=25)
        emitted = []
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)
        self.assertEqual("hold-already-reported", self.operation(A, emitted))
        self.api.history[0]["id"] += 1
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)
        self.assertEqual([23, 23], emitted)
        self.assertEqual([], self.api.sent)

    def test_transient_proof_read_and_failed_alarm_can_recover(self):
        self.stalled_fixture(9151)
        before = copy.deepcopy(self.state)
        lookup = self.api.run
        def fail_read(_):
            raise TimeoutError("fictional provider details")
        def fail_alert(_):
            raise OSError("fictional alert channel failure")
        self.api.run = fail_read
        with self.assertRaises(OSError):
            m.run_observation(self.api, lambda: B, self.state,
                              self.saved.append, NOW, self.recovery, alert=fail_alert)
        self.assertEqual([], self.recovery.data["alerts"])
        self.assertEqual(B, self.recovery.data["observation"])
        emitted = []
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)
        self.assertEqual("hold-already-reported", self.operation("d" * 64, emitted))
        self.assertEqual([21], emitted)
        self.assertEqual("d" * 64, self.recovery.data["observation"])
        self.assertEqual(before, self.state)
        self.assertEqual([], self.api.sent)
        self.api.run = lookup
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)

    def test_retired_run_cannot_hide_an_active_job(self):
        run = self.stalled_fixture(9153)
        self.state["pending"] = None
        run["status"] = "in_progress"
        self.recovery.update(retired={str(run["id"]): dict(run)})
        with self.assertRaises(m.MonitorHealthError) as reported:
            self.tick(B)
        self.assertEqual(23, reported.exception.code)
        self.assertEqual([], self.api.sent)

    def test_unknown_dispatch_never_cancels_another_queued_run(self):
        self.stalled_fixture(9152)
        self.state["pending"]["runId"] = None
        before = copy.deepcopy(self.state)
        emitted = []
        with self.assertRaises(m.MonitorHealthError):
            self.operation(B, emitted)
        self.assertEqual(before, self.state)
        self.assertEqual(B, self.recovery.data["observation"])
        self.assertEqual([], self.api.direct_run_reads)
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
                    patch.object(m, "observe", return_value=A), \
                    patch.object(sys, "argv", ["gmktec-col-monitor.py", "--state", str(state_path)]), \
                    patch.dict(os.environ, {"STAMMTISCH_COL_DISPATCH_TOKEN": "fixture-only"}), \
                    patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaises(SystemExit) as reported:
                    m.main()
                with patch.object(sys, "stdout", new_callable=io.StringIO), self.assertRaises(SystemExit) as repeated:
                    m.main()
            self.assertEqual(23, reported.exception.code)
            self.assertEqual(25, repeated.exception.code)
            self.assertEqual("CoL scheduler requires attention (code 23)\n", stderr.getvalue())
            self.assertFalse(state_path.exists())
        self.assertEqual([], self.api.sent)

    def test_uncertain_dispatch_never_replays_and_can_recover(self):
        self.api.fail = True
        with self.assertRaises(m.MonitorHealthError) as reported:
            self.tick()
        self.assertEqual(22, reported.exception.code)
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
                                lambda s: self.saved.append(copy.deepcopy(s)), NOW, self.recovery))
        self.assertIsNone(self.state["pending"]["fingerprint"])
        self.api.record(self.api.sent[0])
        self.assertEqual("unchanged", self.tick())
        self.assertEqual(A, self.state["lastRequestedFingerprint"])
        self.assertEqual(1, len(self.api.sent))
        with self.assertRaises(TimeoutError):
            m.tick(self.api, failed_source, self.state,
                   lambda s: self.saved.append(copy.deepcopy(s)), NOW, self.recovery)
        self.assertEqual(1, len(self.api.sent))

    def test_skipped_attempt_does_not_consume_observation(self):
        self.tick()
        self.api.record(self.api.sent[0], conclusion="skipped")
        self.assertEqual("dispatched", self.tick())
        self.assertIsNone(self.state["lastRequestedFingerprint"])


if __name__ == "__main__":
    unittest.main()
