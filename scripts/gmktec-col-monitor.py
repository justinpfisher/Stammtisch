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
# GitHub's cancellation backend confirmed this exact December 7 run never
# entered the queue. Its listing still shows a jobless, untouched placeholder.
UNQUEUED_RUN = {
    "id": 47899782403, "workflow_id": WORKFLOW, "head_branch": "main",
    "event": "workflow_dispatch", "run_attempt": 1, "status": "queued",
    "conclusion": None, "display_title": "Celebration sheet monitor",
    "check_suite_id": 129498865496,
    "created_at": "2026-12-07T19:15:16Z", "updated_at": "2026-12-07T19:15:16Z",
}


class MonitorHealthError(RuntimeError):
    """A stable exit code for the existing Windows Task Scheduler history."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code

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

    def request(self, path, *, payload=None, params=None):
        # No implicit retry or redirect of a potentially accepted POST.
        r = self.session.request("GET" if payload is None else "POST",
            f"https://api.github.com/repos/{REPO}{path}", json=payload, params=params,
            timeout=30, allow_redirects=False)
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
        return self.request(f"/actions/runs/{run_id}")

    def run_has_no_jobs(self, run_id):
        jobs = self.request(f"/actions/runs/{run_id}/jobs")
        return jobs.get("total_count") == 0 and jobs.get("jobs") == []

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


def reconcile_unqueued_run(api, runs, state, save):
    run_id = UNQUEUED_RUN["id"]
    pending = state["pending"]
    owns_run = pending is not None and pending["runId"] == run_id
    candidates = [run for run in runs if run["id"] == run_id]
    if len(candidates) > 1:
        raise MonitorHealthError(22, "Duplicate unqueued run receipt")
    if not candidates and not owns_run:
        return runs
    if candidates and any(key not in candidates[0] or candidates[0][key] != value
                          for key, value in UNQUEUED_RUN.items()):
        return runs
    try:
        run = api.run(run_id)
        if any(key not in run or run[key] != value for key, value in UNQUEUED_RUN.items()):
            return runs
        if not api.run_has_no_jobs(run_id):
            return runs
    except Exception as exc:
        raise MonitorHealthError(21, "Unqueued run read failed") from exc
    if owns_run:
        gap = instant(run["created_at"]) - instant(pending["at"])
        if not 0 <= gap.total_seconds() <= 30:
            raise MonitorHealthError(22, "Unqueued run does not match pending dispatch time")
        # This run never represented a Sheet observation. Keep the previous
        # fingerprint and let the normal next check decide whether work is due.
        state["pending"] = None
        save(state)
    return [run for run in runs if run["id"] != run_id]


def tick(api, source, state, save, now):
    try:
        if not api.enabled():
            return "paused"
        runs = api.runs()
    except Exception as exc:
        raise MonitorHealthError(21, "GitHub read failed") from exc
    runs = reconcile_unqueued_run(api, runs, state, save)
    pending = state["pending"]
    if pending is not None:
        matches = [r for r in runs if r["event"] == "workflow_dispatch" and
                   r["display_title"] == f'CoL GMKtec {pending["request"]}' and
                   (pending["runId"] is None or r["id"] == pending["runId"])]
        if len(matches) > 1:
            raise MonitorHealthError(22, "Duplicate request receipt")
        if not matches:
            if (now - instant(pending["at"])).total_seconds() >= RECEIPT_WAIT:
                raise MonitorHealthError(22, "Dispatch outcome unknown; reconcile exact request before retry")
            return "awaiting-receipt"
        if matches[0]["status"] != "completed":
            if (now - instant(matches[0]["created_at"])).total_seconds() >= RECEIPT_WAIT:
                raise MonitorHealthError(23, "Matching hosted run remained active past the receipt window")
            return "in-progress"
        # A completed attempt (even a safe validation hold) consumes this
        # observation, NOT the publication baseline. Reconcile again hourly.
        # A pause-skipped run does not consume the observation.
        if matches[0]["conclusion"] != "skipped" and pending["fingerprint"] is not None:
            state["lastRequestedFingerprint"] = pending["fingerprint"]
        state["pending"] = None
        save(state)
    if any(r["status"] != "completed" and
           (now - instant(r["created_at"])).total_seconds() >= RECEIPT_WAIT for r in runs):
        raise MonitorHealthError(23, "A hosted run remained active past the receipt window")
    if any(r["status"] != "completed" for r in runs):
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
    run_id = api.dispatch(request_id)
    state["pending"]["runId"] = run_id
    save(state)
    return "dispatched" if digest is not None else "reconciliation-dispatched-probe-failed"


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
            result = tick(api, observe, state, lambda value: save_state(path, value),
                          datetime.now(timezone.utc))
        except MonitorHealthError as exc:
            # SystemExit also reaches Task Scheduler through the installed launcher.
            print(f"CoL scheduler requires attention (code {exc.code})", file=sys.stderr)
            raise SystemExit(exc.code) from None
        print(f"CoL scheduler: {result}")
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
