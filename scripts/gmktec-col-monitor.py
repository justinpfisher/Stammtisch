"""GMKtec ten-minute, read-only CoL source probe; GitHub remains the only publisher.

Run only from a private scheduled-task identity. No raw workbook, token, digest,
or provider exception is written to stdout or the repository. A local observation
fingerprint is NOT the authoritative encrypted publication baseline.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import sys
import uuid
from datetime import datetime, timezone

MODULE = pathlib.Path(__file__).with_name("monitor-celebration-sheet.py")
SPEC = importlib.util.spec_from_file_location("col_source_monitor", MODULE)
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)

REPO = "justinpfisher/Stammtisch"
WORKFLOW = 374000240
PATH = f"/actions/workflows/{WORKFLOW}"
PAUSE = "CELEBRATION_SHEET_MONITOR_ENABLED"
API_VERSION = "2026-03-10"
FIELDS = ("spreadsheetId,properties(title,locale,timeZone),namedRanges,"
          "sheets(properties(sheetId,title,sheetType,gridProperties(rowCount,columnCount)),"
          "merges,data(startRow,startColumn,rowData(values(userEnteredValue))))")
HOUR = 3600
RECEIPT_WAIT = 1200
RECOVERY_TIMEOUT = 12
RETIRED_RUN_LIMIT = 12
ALERT_LIMIT = 32
RUN_FIELDS = ("id", "workflow_id", "head_branch", "event", "run_attempt", "status",
              "conclusion", "display_title", "check_suite_id", "head_sha", "created_at",
              "updated_at", "run_started_at")
# GitHub's cancellation backend confirmed this exact December 7 run never
# entered the queue. Its listing still shows a jobless, untouched placeholder.
UNQUEUED_RUN = {
    "id": 47899782403, "workflow_id": WORKFLOW, "head_branch": "main",
    "event": "workflow_dispatch", "run_attempt": 1, "status": "queued",
    "conclusion": None, "display_title": "Celebration sheet monitor",
    "check_suite_id": 129498865496, "head_sha": "dca1bbefe0259824b54b1d39bddffdbe5e9577be",
    "created_at": "2026-12-07T19:15:16Z", "updated_at": "2026-12-07T19:15:16Z",
    "run_started_at": "2026-12-07T19:15:16Z",
}


class MonitorHealthError(RuntimeError):
    """A stable exit code for the existing Windows Task Scheduler history."""
    def __init__(self, code, message, episode=None):
        super().__init__(message)
        self.code = code
        self.episode = episode

NATIVE_DISPATCH_ALLOWANCE = 180  # Windows task ExecutionTimeLimit.
HEX = re.compile(r"^[a-f0-9]{64}$")
REQUEST = re.compile(r"^[a-f0-9]{32}$")
NATIVE_RUN_TITLE = re.compile(r"CoL GMKtec [a-f0-9]{32}")


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Missing time zone")
    return dt


def fingerprint(workbook):
    if workbook.get("spreadsheetId") != monitor.DEFAULT_SHEET_ID:
        raise ValueError("Unexpected source")
    snapshot = monitor.semantic_snapshot(workbook)
    if len(snapshot["sheets"]) != len(workbook["sheets"]):
        raise ValueError("Duplicate source tab")
    # Strip even unexpected effective/format fields. Preserve coordinates,
    # entered literals and formulas, sheet identity/shape, and named ranges.
    for sheet in snapshot["sheets"].values():
        entered = {k: v["userEnteredValue"] for k, v in sheet.get("cells", {}).items()
                   if "userEnteredValue" in v}
        properties = sheet["properties"]
        sheet.clear()
        sheet.update(properties={k: properties[k] for k in
                     ("sheetId", "title", "sheetType", "gridProperties") if k in properties},
                     cells=entered)
    if not any(s["cells"] for s in snapshot["sheets"].values()):
        raise ValueError("No entered source cells")
    canonical = {k: snapshot[k] for k in
                 ("spreadsheetId", "properties", "namedRanges", "sheets") if k in snapshot}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def observe():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    file = pathlib.Path(os.environ["STAMMTISCH_COL_GOOGLE_CREDENTIAL_FILE"])
    credentials = service_account.Credentials.from_service_account_file(
        str(file), scopes=monitor.SCOPES)
    with AuthorizedSession(credentials) as session:
        response = session.get(
            f"https://sheets.googleapis.com/v4/spreadsheets/{monitor.DEFAULT_SHEET_ID}",
            params={"fields": FIELDS}, timeout=45, allow_redirects=False)
        response.raise_for_status()
        return fingerprint(response.json())


class GitHub:
    def __init__(self, token):
        import requests
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION})

    def request(self, path, *, payload=None, params=None, timeout=30):
        # No implicit retry or redirect of a potentially accepted POST.
        r = self.session.request("GET" if payload is None else "POST",
            f"https://api.github.com/repos/{REPO}{path}", json=payload, params=params,
            timeout=timeout, allow_redirects=False)
        if r.status_code != 200:
            raise RuntimeError("GitHub request not confirmed")
        return r.json()

    def enabled(self):
        workflow = self.request(PATH)
        if workflow["id"] != WORKFLOW or workflow["path"] != ".github/workflows/celebration-sheet-monitor.yml":
            raise ValueError("Unexpected workflow")
        if workflow["state"] != "active":
            return False
        # A successful list response distinguishes an absent variable from
        # an access-denied/ambiguous 404. No variable values are logged.
        for page in range(1, 11):
            data = self.request("/actions/variables", params={"per_page": 100, "page": page})
            variables = data["variables"]
            for var in variables:
                if var["name"] == PAUSE:
                    return var["value"].lower() != "false"
            if len(variables) < 100 or page * 100 >= data["total_count"]:
                return True
        raise ValueError("Variable listing incomplete")

    def runs(self):
        data = self.request(PATH + "/runs", params={"branch": "main", "per_page": 100})
        runs = data["workflow_runs"]
        if any(r["workflow_id"] != WORKFLOW or r["head_branch"] != "main" for r in runs):
            raise ValueError("Unexpected run history")
        return runs

    def run(self, run_id):
        return self.request(f"/actions/runs/{run_id}", timeout=RECOVERY_TIMEOUT)

    def run_has_no_jobs(self, run_id):
        jobs = self.request(f"/actions/runs/{run_id}/jobs", timeout=RECOVERY_TIMEOUT)
        return jobs.get("total_count") == 0 and jobs.get("jobs") == []

    def reconciled(self, run_id):
        receipt = self.request(f"/actions/runs/{run_id}/jobs", timeout=RECOVERY_TIMEOUT)
        jobs = receipt["jobs"]
        if len(jobs) != 1 or jobs[0]["name"] != "monitor" or jobs[0]["conclusion"] != "success":
            return False
        steps = {step["name"] for step in jobs[0]["steps"] if step["conclusion"] == "success"}
        return {"Verify visitor-facing website register", "Upload encrypted baseline and report"} <= steps

    def dispatch(self, request_id):
        result = self.request(PATH + "/dispatches", payload={"ref": "main",
            "inputs": {"initialize": False, "gmktec_request_id": request_id}})
        run_id = result["workflow_run_id"]
        if type(run_id) is not int or run_id <= 0:
            raise ValueError("No confirmed run ID")
        return run_id


def new_state():
    return {"version": 1, "lastRequestedFingerprint": None, "pending": None}


def load_state(path):
    if not path.exists():
        return new_state()
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("version") != 1 or set(state) != set(new_state()):
        raise ValueError("Unknown local observation state")
    old = state["lastRequestedFingerprint"]
    if old is not None and not HEX.fullmatch(old):
        raise ValueError("Invalid observation state")
    pending = state["pending"]
    if pending is not None:
        if not REQUEST.fullmatch(pending["request"]) or (pending["fingerprint"] is not None and
                not HEX.fullmatch(pending["fingerprint"])):
            raise ValueError("Invalid pending request")
        instant(pending["at"])
        if pending["runId"] is not None and (type(pending["runId"]) is not int or pending["runId"] <= 0):
            raise ValueError("Invalid run ID")
    return state


def save_state(path, state):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def new_recovery():
    return {"version": 1, "retired": {str(UNQUEUED_RUN["id"]): dict(UNQUEUED_RUN)},
            "observation": None, "fallbackRunId": None, "alerts": []}


class Recovery:
    def __init__(self, data, save):
        self.data = data
        self.save = save

    def update(self, **changes):
        updated = {**self.data, **changes}
        if updated != self.data:
            self.save(updated)
            self.data = updated


def load_recovery(path):
    if not path.exists():
        return new_recovery()
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("version") != 1 or set(data) != set(new_recovery())
            or not isinstance(data["retired"], dict) or len(data["retired"]) > RETIRED_RUN_LIMIT
            or not isinstance(data["alerts"], list) or len(data["alerts"]) > ALERT_LIMIT):
        raise ValueError("Unknown local recovery state")
    return data


def run_snapshot(run):
    if all(key in run for key in RUN_FIELDS):
        return {key: run[key] for key in RUN_FIELDS}
    return None


def pristine_queue(run):
    return (run["workflow_id"] == WORKFLOW and run["head_branch"] == "main"
            and run["event"] == "workflow_dispatch" and run["run_attempt"] == 1
            and run["status"] == "queued" and run["conclusion"] is None
            and run["created_at"] == run["updated_at"] == run["run_started_at"])


def remove_retired_runs(api, runs, recovery):
    allowed = []
    for run in runs:
        proof = recovery.data["retired"].get(str(run["id"]))
        try:
            if (proof is not None and proof == run_snapshot(run) and pristine_queue(proof)
                    and proof == run_snapshot(api.run(run["id"])) and api.run_has_no_jobs(run["id"])):
                continue
        except Exception as exc:
            raise MonitorHealthError(21, "Retired run read failed") from exc
        allowed.append(run)
    return allowed


def verify_stalled_run(api, listed, pending, recovery):
    run_id = pending["runId"] if pending["runId"] is not None else listed["id"]
    title = f'CoL GMKtec {pending["request"]}'
    try:
        run = run_snapshot(api.run(run_id))
        if (run is None or (listed is not None and run != run_snapshot(listed))
                or run["id"] != run_id or run["workflow_id"] != WORKFLOW
                or run["head_branch"] != "main" or run["event"] != "workflow_dispatch"
                or run["run_attempt"] != 1
                or (run["display_title"] != title and not (
                    pending["runId"] is not None and run["display_title"] == "Celebration sheet monitor"))
                or instant(run["created_at"]) < instant(pending["at"]).replace(microsecond=0)):
            return None
        if run["status"] == "completed" and run["conclusion"] not in (None, "cancelled", "startup_failure"):
            # A returned run ID can replace the missing title. A successful
            # generic receipt must also show the actual publisher job steps.
            if (run["display_title"] == title
                    or run["conclusion"] == "success" and api.reconciled(run["id"])):
                return run, run["conclusion"] != "skipped"
        sterile = (run["status"] == "completed" and run["conclusion"] in ("cancelled", "startup_failure")
                   or pristine_queue(run) and recovery.data["retired"].get(str(run_id)) == run)
        if sterile and api.run_has_no_jobs(run_id):
            return run, False
    except Exception as exc:
        raise MonitorHealthError(21, "Stalled run read failed") from exc
    return None


def note_hosted_reconciliation(api, runs, after, recovery):
    # The hosted fallback can prove a fresh register while local intent is
    # still held. Its success never clears or retries that intent.
    latest = max((run for run in runs if run["event"] == "schedule"
                  and run["status"] == "completed" and run["conclusion"] == "success"
                  and instant(run["created_at"]) > after),
                 key=lambda run: instant(run["created_at"]), default=None)
    if latest is None or recovery.data["fallbackRunId"] == latest["id"]:
        return
    try:
        verified = api.reconciled(latest["id"])
    except Exception:
        return
    if verified:
        recovery.update(fallbackRunId=latest["id"])
        print("CoL hosted fallback verified the public register while native dispatch was held")


def resolve_pending(api, runs, state, save, now, recovery):
    pending = state["pending"]
    title = f'CoL GMKtec {pending["request"]}'
    candidates = [run for run in runs if run["id"] == pending["runId"] or run["display_title"] == title]
    if len(candidates) > 1:
        raise MonitorHealthError(22, "Duplicate request receipt")
    listed = candidates[0] if candidates else None
    named = (listed is not None and listed["event"] == "workflow_dispatch"
             and listed["display_title"] == title
             and (pending["runId"] is None or listed["id"] == pending["runId"]))
    resolved = None
    age = now - instant(pending["at"])
    if age.total_seconds() >= RECEIPT_WAIT:
        if listed is not None or pending["runId"] is not None:
            resolved = verify_stalled_run(api, listed, pending, recovery)
        if resolved is None:
            note_hosted_reconciliation(api, runs, instant(pending["at"]), recovery)
            if listed is None:
                raise MonitorHealthError(22, "Dispatch outcome unknown")
            raise MonitorHealthError(23, "Hosted run remains unresolved")
    elif named and listed["status"] == "completed" and listed["conclusion"] not in (None, "cancelled", "startup_failure"):
        resolved = listed, listed["conclusion"] != "skipped"
    if resolved is None:
        return None
    run, consumed = resolved
    if consumed and pending["fingerprint"] is not None:
        state["lastRequestedFingerprint"] = pending["fingerprint"]
    state["pending"] = None
    save(state)
    if run["status"] != "completed" or run["conclusion"] in ("cancelled", "startup_failure"):
        return [other for other in runs if other["id"] != run["id"]]
    if listed is None:
        return [*runs, run]
    return runs


def tick(api, source, state, save, now, recovery):
    try:
        if not api.enabled():
            return "paused"
        runs = api.runs()
    except Exception as exc:
        raise MonitorHealthError(21, "GitHub read failed") from exc
    if state["pending"] is not None:
        runs = resolve_pending(api, runs, state, save, now, recovery)
        if runs is None:
            return "awaiting-receipt"
    runs = remove_retired_runs(api, runs, recovery)
    active = [run for run in runs if run["status"] != "completed"]
    if active:
        stale = [run for run in active if (now - instant(run["created_at"])).total_seconds() >= RECEIPT_WAIT]
        if stale:
            note_hosted_reconciliation(api, runs, min(instant(run["created_at"]) for run in stale), recovery)
            episode = "hosted:" + ",".join(sorted(str(run["id"]) for run in stale))
            raise MonitorHealthError(23, "A hosted run remained active past the receipt window", episode)
        return "in-progress"
    latest = max(runs, key=lambda run: instant(run["created_at"]), default=None)
    interval = HOUR
    if (latest and latest["event"] == "workflow_dispatch"
            and NATIVE_RUN_TITLE.fullmatch(latest["display_title"])):
        # GitHub records creation after the native tick begins. That delay can move
        # an hourly reconciliation to the next ten-minute slot.
        interval -= NATIVE_DISPATCH_ALLOWANCE
    due = latest is None or (now - instant(latest["created_at"])).total_seconds() >= interval
    try:
        digest = source()
        if not HEX.fullmatch(digest):
            raise ValueError("Invalid observation")
    except Exception:
        # A failed local read must not defeat an otherwise due independent
        # hosted reconciliation. Do not acknowledge any source fingerprint.
        if not due:
            raise
        digest = None
    if not due and state["lastRequestedFingerprint"] == digest:
        return "unchanged"
    # Persist intent before sending. A crash/timeout is ambiguous, so later
    # ticks search the exact request marker; they never replay that POST.
    request_id = uuid.uuid4().hex
    state["pending"] = {"request": request_id, "fingerprint": digest,
                        "at": now.isoformat(), "runId": None}
    save(state)
    try:
        run_id = api.dispatch(request_id)
    except Exception as exc:
        raise MonitorHealthError(22, "Dispatch outcome unconfirmed") from exc
    state["pending"]["runId"] = run_id
    save(state)
    return "dispatched" if digest is not None else "reconciliation-dispatched-probe-failed"


def remember_held_observation(source, recovery):
    try:
        observed = source()
        if not HEX.fullmatch(observed):
            return
    except Exception:
        return
    recovery.update(observation=observed)


def run_observation(api, source, state, save, now, recovery, *, alert=None):
    if alert is None:
        def alert(code):
            print(f"CoL scheduler requires attention (code {code})", file=sys.stderr, flush=True)
    try:
        result = tick(api, source, state, save, now, recovery)
    except MonitorHealthError as exc:
        remember_held_observation(source, recovery)
        pending = state["pending"]
        episode = pending["request"] if pending is not None else (exc.episode or "hosted-monitor")
        alerts = recovery.data["alerts"]
        entry = {"episode": episode, "code": exc.code}
        if entry in alerts:
            return "hold-already-reported"
        # A failed alert leaves the episode eligible on the next native tick.
        alert(exc.code)
        recovery.update(alerts=(alerts + [entry])[-ALERT_LIMIT:])
        raise
    if result in ("in-progress", "awaiting-receipt"):
        remember_held_observation(source, recovery)
    elif result in ("dispatched", "unchanged"):
        recovery.update(alerts=[], observation=None, fallbackRunId=None)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=pathlib.Path)
    parser.add_argument("--observe-only", action="store_true")
    args = parser.parse_args()
    if args.observe_only:
        observe()
        print("CoL source observation succeeded (no dispatch or state write)")
        return
    if args.state is None or os.name != "nt":
        raise ValueError("Windows task and private state path required")
    path = args.state.resolve()
    if path.is_relative_to(MODULE.parents[1].resolve()) or not path.parent.is_dir():
        raise ValueError("State must be outside checkout in existing private directory")
    import msvcrt
    with path.with_suffix(".lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print("CoL monitor already running")
            return
        api = GitHub(os.environ["STAMMTISCH_COL_DISPATCH_TOKEN"])
        try:
            state = load_state(path)
            recovery_path = path.with_name(path.stem + "-recovery.json")
            recovery = Recovery(load_recovery(recovery_path), lambda value: save_state(recovery_path, value))
            result = run_observation(api, observe, state, lambda value: save_state(path, value),
                                     datetime.now(timezone.utc), recovery)
        except MonitorHealthError as exc:
            # SystemExit reaches Task Scheduler through the installed launcher.
            raise SystemExit(exc.code) from None
        print(f"CoL scheduler: {result}")
        if result == "hold-already-reported":
            raise SystemExit(25)
        if result == "reconciliation-dispatched-probe-failed":
            raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Provider exceptions may include sensitive URLs or response content.
        print(f"CoL scheduler requires attention ({type(exc).__name__}); inspect private task state",
              file=sys.stderr)
        raise SystemExit(1)
