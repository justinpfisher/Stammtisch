"""Fail-closed CoL push: pilot only until an explicit, separately gated go-live."""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import uuid
import math
import unicodedata
from http.client import HTTPException
from zoneinfo import ZoneInfo
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

ROOT = pathlib.Path(__file__).resolve().parents[1]
TITLE = "[Automation] Celebration push delivery checkpoint"
REVIEW_TITLE = "Celebration web push: delivery requires review"
MARKER = "<!-- stammtisch-col-push-ledger-v1 -->"
BASE = "https://api.onesignal.com/notifications"
LINK = "https://stammtischbrewery.com/celebration.html"
UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
# Never replay the retired #378 reservations if an older checkpoint reappears.
HELD_PUSH_KEYS = frozenset({
    "5f1b573b48c78b26def5a81dc9f73cb9230488f2322ed965436da30151fa647f",
    "fea4310a19323f1b96d6e348160b4dbdcbc7ffd0cb810fbf5e5c0a5cfce38cdc",
})
HELD_REISSUE = "held_378_reissue"
HELD_REISSUE_ORDER = ("michael caine:1933-03-14", "warren buffett:1930-08-30")


class OneSignalUnknownResponse(RuntimeError):
    """The provider response did not establish an outcome."""

    def __init__(self):
        super().__init__("Unexpected OneSignal response; review required")


class OneSignalPartialDelivery(RuntimeError):
    """The provider created a message but reported recipient errors."""


PROVIDER_ERRORS = (HTTPException, OSError, OneSignalUnknownResponse)
REPORT_WAIT = dt.timedelta(days=1)
RECOVERY_READS_PER_RUN = 4


class RejectProviderRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward a provider authorization header or request off origin.
        raise OneSignalUnknownResponse()


onesignal_open = build_opener(RejectProviderRedirects()).open


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sync = load("col_push_sync", "sync-celebration-sheet.py")
verify = load("col_push_verify", "verify-celebration-publication.py")


def digest(data):
    raw = json.dumps(sync.public_material(data), sort_keys=True, ensure_ascii=False,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def identity(pick):
    name = unicodedata.normalize("NFD", pick["name"])
    name = "".join(c for c in name if not unicodedata.combining(c)).lower()
    name = name.replace("’", "'").replace("‘", "'").strip()
    return name + ":" + pick["born"]


def anchor(pick):
    name = identity(pick).rsplit(":", 1)[0]
    return "commemoration-" + re.sub(r"[^a-z0-9]+", "-", name).strip("-") + "-" + pick["born"]


def groups(data):
    result = {}
    for member in data["members"]:
        for pick in member["picks"]:
            result.setdefault(identity(pick), []).append((member, pick))
    return result


def reported(pick):
    return bool(pick.get("dateOfPassing") or pick.get("actualDeathDate")
                or (pick.get("dateSource") or {}).get("dateOfPassing") or pick.get("counted"))


def known_passings(data):
    return sorted(key for key, entries in groups(data).items()
                  if any(reported(p) for _, p in entries))


def retained_evidence(member_id, pick, confirmations):
    evidence = sync.verified_evidence(pick)
    if evidence:
        return evidence
    for record in confirmations:
        if (record.get("memberId"), record.get("name"), record.get("born")) == (
            member_id, pick["name"], pick["born"]
        ):
            evidence = sync.verified_evidence(pick, record)
            if evidence:
                return evidence
    return None


def event_notifications(before, after, seen, not_before, confirmations=()):
    """One packet per newly recorded person, never score deltas or estimated values.

    Counted source rows are the Sheet's actual allocations, already reconciled
    by the publisher. Repeat that reconciliation and arithmetic check here.
    Unknown, disputed, partial allocations remain unsent for review.
    """
    if not before or before.get("year") != after.get("year"):
        raise RuntimeError("Missing baseline or changed season; review required")
    prior = groups(before)
    additive = sync.authority.award_points(after)
    drought = {a["pickId"]: a for a in after.get("ruleAwards", []) if a["kind"] == "drought"}
    events = []
    for key, entries in groups(after).items():
        if key in seen or key not in prior:
            continue  # new list insertions are not proof of a new passing
        # An independently confirmed passing already present in the baseline
        # is historical, even if somebody adds its points or discovery date now.
        if any(reported(p) for _, p in prior[key]):
            continue
        dates = {p.get("dateOfPassing") for _, p in entries if p.get("dateOfPassing")}
        if not dates:
            continue
        if len(dates) != 1:
            continue
        discovered = next(iter(dates))
        if discovered < not_before or discovered > after["asOf"]:
            continue
        evidence = [retained_evidence(m["id"], p, confirmations) for m, p in entries]
        evidence = [e for e in evidence if e]
        deaths = {e["actualDeathDate"] for e in evidence}
        if len(deaths) != 1:
            continue
        death = next(iter(deaths))
        # Backfilled historical deaths and inconsistent discovery dates do not
        # generate news. A verified passing must be within the active window.
        if death < not_before or death > discovered:
            continue
        recipients, valid = {}, True
        for member, pick in entries:
            if (pick.get("needsReview") or pick.get("disputed") or
                    pick.get("pointsConfirmed") is False or not pick.get("dateOfPassing")):
                valid = False
                break
            points = pick.get("points")
            if isinstance(points, bool) or not isinstance(points, (int, float)) or not math.isfinite(points):
                valid = False
                break
            if not pick.get("counted"):
                # An unawarded list entry may indicate unfinished Birthday
                # Buffet allocation. Require a reviewed explicit allocation.
                if not pick.get("allocationDecision"):
                    valid = False
                    break
                continue
            if (sum(p["points"] for p in member["picks"] if p.get("counted"))
                    + additive.get(member["id"], 0) != member["score"]):
                valid = False
                break
            born, died = dt.date.fromisoformat(pick["born"]), dt.date.fromisoformat(death)
            age = died.year - born.year - ((died.month, died.day) < (born.month, born.day))
            base = 10 if age == 100 else 100 - age
            expected = base * (2 if pick["pick"] in (1, 50) or pick.get("marker") in ("diamond", "orange") else 1)
            if points != expected and not pick.get("allocationDecision"):
                valid = False
                break
            recipients.setdefault(member["id"], {"name": member["name"], "points": 0})["points"] += points
        if not valid or not recipients:
            continue
        # A valid Drought adjustment is supplemental to this exact counted
        # passing, never an independent notification identity.
        for member, pick in entries:
            bonus = drought.get(pick["id"])
            if bonus and bonus["memberId"] == member["id"] and bonus["name"] == pick["name"]:
                recipients.setdefault(member["id"], {"name": member["name"], "points": 0})["points"] += bonus["points"]
        person = entries[0][1]
        allocations = sorted(recipients.values(), key=lambda r: r["name"])
        signed = lambda value: format(value, "+g")
        if len(allocations) == 1:
            r = allocations[0]
            message = f"{r['name']} receives {signed(r['points'])} points."
        else:
            message = "; ".join(f"{r['name']} {signed(r['points'])}" for r in allocations) + " points."
        # Never truncate away a recipient or their signed points.
        if len(message) > 240:
            continue
        events.append({"event_id": key, "title": f"{person['name']}: Celebration of Life",
                       "message": message, "url": LINK + "#" + anchor(person)})
    return events


def key_is_fresh(date_text, now=None):
    created = dt.datetime.fromisoformat(date_text.replace("Z", "+00:00"))
    now = now or dt.datetime.now(dt.timezone.utc)
    return dt.timedelta(0) <= now - created < dt.timedelta(days=25)


def body(state):
    return (MARKER + "\nAutomated checkpoint for public CoL data. "
            "No subscriber IDs, telephone numbers or credentials are stored here.\n"
            + json.dumps(state, sort_keys=True, indent=2) + "\n")


def parse(text):
    if MARKER not in (text or ""):
        raise ValueError("Missing checkpoint marker")
    state = json.loads(text.split(MARKER, 1)[1].split("\n", 2)[2])
    if state.get("version") not in (1, 2) or state.get("mode") != "live" or not re.fullmatch(
            r"[0-9a-f]{64}", state.get("last_digest", "")):
        raise ValueError("Invalid checkpoint")
    return state


def api(url, token, payload=None, method="GET"):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Stammtisch-CoL-Push/1.0",
               "Authorization": "Bearer " + token}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, headers=headers, method=method,
                  data=json.dumps(payload).encode() if payload is not None else None)
    with urlopen(req, timeout=20) as result:
        return json.loads(result.read(1000000))


class Ledger:
    def __init__(self, repository, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) or not token:
            raise ValueError("Invalid GitHub checkpoint authorization")
        self.url = "https://api.github.com/repos/" + repository
        self.web_url = "https://github.com/" + repository
        self.token = token

    def pages(self, path):
        separator = "&" if "?" in path else "?"
        for page in range(1, 22):
            values = api(self.url + f"{path}{separator}per_page=100&page={page}", self.token)
            yield from values
            if len(values) < 100:
                return
        raise RuntimeError("GitHub push checkpoint listing is incomplete")

    def issues(self, title, status):
        return (issue for issue in self.pages("/issues?state=" + status)
                if issue.get("title") == title and "pull_request" not in issue)

    def find(self):
        return next(self.issues(TITLE, "open"), None)

    def create(self, state):
        return api(self.url + "/issues", self.token,
                   {"title": TITLE, "body": body(state)}, "POST")

    def update(self, issue, state):
        return api(self.url + "/issues/" + str(issue["number"]), self.token,
                   {"body": body(state)}, "PATCH")

    def report_delivery(self, event_id, receipt):
        # Reuse the existing failure issue. Read back the marker before
        # retrying a notice whose GitHub acknowledgement was lost.
        marker = "<!-- col-push-delivery:" + hashlib.sha256(event_id.encode()).hexdigest() + " -->"
        run = receipt["create_run"]
        if not run.isascii() or not run.isdecimal():
            raise ValueError("Missing ordinary sender run identity")
        message = (f"An ordinary CoL push needs owner review ({receipt['outcome']}). "
                   f"Check the provider report using [the sender run]({self.web_url}/actions/runs/{run}) "
                   f"and the delivery checkpoint.\n\n{marker}")
        open_issue = None
        for issue in self.issues(REVIEW_TITLE, "all"):
            number = issue["number"]
            if marker in (issue.get("body") or "") or any(
                    marker in (comment.get("body") or "")
                    for comment in self.pages(f"/issues/{number}/comments")):
                return number
            if open_issue is None and issue.get("state") == "open":
                open_issue = number
        if open_issue is None:
            written = api(self.url + "/issues", self.token, {"title": REVIEW_TITLE, "body": message}, "POST")
            open_issue = written["number"]
        else:
            written = api(self.url + f"/issues/{open_issue}/comments", self.token, {"body": message}, "POST")
        if marker not in written.get("body", ""):
            raise RuntimeError("Push review issue acknowledgement was not verified")
        return open_issue


def configuration(cfg, mode):
    if (cfg.get("schemaVersion") != 1 or cfg.get("mode") != mode or
            cfg.get("audience") != "any_visitor_who_opts_in" or
            cfg.get("source") != "celebration_of_life_only" or
            not UUID.fullmatch(cfg.get("oneSignalAppId", ""))):
        raise ValueError("Website notification configuration is not authorised")
    return cfg["oneSignalAppId"]


def payload(app_id, text, key, recipients="public", title="Stammtisch CoL pilot test", url=LINK):
    data = {"app_id": app_id, "target_channel": "push", "idempotency_key": key,
            "name": "Stammtisch CoL published update",
            "headings": {"en": title},
            "contents": {"en": text}, "url": url, "ttl": 86400}
    if recipients == "public":
        data.update(included_segments=["Total Subscriptions"], isAnyWeb=True,
                    isIos=False, isAndroid=False, isHuawei=False, isWP_WNS=False, isAdm=False)
    else:
        if not isinstance(recipients, list) or not 1 <= len(recipients) <= 10 or any(
                not isinstance(x, str) or not UUID.fullmatch(x) for x in recipients):
            raise ValueError("Pilot device list is missing or invalid")
        data["include_subscription_ids"] = recipients
    return data


def valid_message_id(value):
    return isinstance(value, str) and UUID.fullmatch(value) is not None and uuid.UUID(value).version == 4


def create_message(key, data):
    if not key:
        raise ValueError("OneSignal REST key is not configured")
    req = Request(BASE, method="POST", data=json.dumps(data).encode(), headers={
        "Authorization": "Key " + key, "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json", "User-Agent": "Stammtisch-CoL-Push/1.0"})
    with onesignal_open(req, timeout=25) as response:
        try:
            result = json.loads(response.read(1000000))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise OneSignalUnknownResponse() from None
    if not isinstance(result, dict):
        raise OneSignalUnknownResponse()
    message_id = result.get("id")
    errors = result.get("errors")
    if valid_message_id(message_id):
        if errors is None or errors == {} or errors == []:
            return "accepted", message_id
        if isinstance(errors, dict) and all(
                kind.startswith("invalid_") and isinstance(details, (list, dict)) and details
                for kind, details in errors.items()):
            return "accepted_partial", message_id
        return "unknown", message_id
    # The known empty-audience response may omit the recipient count.
    # An explicit count must still be the integer zero.
    recipients = result.get("recipients", 0)
    if (message_id == "" and errors == ["All included players are not subscribed"]
            and type(recipients) is int and recipients == 0
            and result.keys() <= {"id", "errors", "recipients", "external_id"}
            and result.get("external_id") in (None, data.get("idempotency_key"))):
        return "no_recipients", None
    raise OneSignalUnknownResponse()


def send(key, data):
    outcome, _ = create_message(key, data)
    if outcome == "unknown":
        raise OneSignalUnknownResponse()
    return outcome


def provider_read(key, path):
    request = Request(BASE + path, headers={
        "Authorization": "Key " + key, "Accept": "application/json",
        "User-Agent": "Stammtisch-CoL-Push/1.0"})
    with onesignal_open(request, timeout=25) as response:
        raw = response.read(1_000_001)
    try:
        result = json.loads(raw) if len(raw) <= 1_000_000 else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise OneSignalUnknownResponse() from None
    if not isinstance(result, dict):
        raise OneSignalUnknownResponse()
    return result


def message_digest(message_id):
    return hashlib.sha256(message_id.lower().encode()).hexdigest()


def recover_message_id(key, app_id, fingerprint):
    # A matching UUID digest is positive evidence. Absence from bounded
    # history is never permission to repeat a Create.
    for offset in range(0, 200, 50):
        result = provider_read(key, f"?app_id={app_id}&kind=1&limit=50&offset={offset}")
        messages = result.get("notifications")
        if not isinstance(messages, list) or len(messages) > 50:
            break
        for message in messages:
            if not isinstance(message, dict):
                raise OneSignalUnknownResponse()
            message_id = message.get("id")
            if (message.get("app_id") == app_id and valid_message_id(message_id)
                    and message_digest(message_id) == fingerprint):
                return message_id
        if len(messages) < 50:
            break
    raise OneSignalUnknownResponse()


def delivery_outcome(key, packet, message_id, creation):
    receipt = provider_read(key, f"/{message_id}?app_id={packet['app_id']}")
    if (receipt.get("id") != message_id or receipt.get("app_id") != packet["app_id"]
            or receipt.get("headings") != packet["headings"]
            or receipt.get("contents") != packet["contents"]
            or packet["url"] not in (receipt.get("url"), receipt.get("web_url"))):
        raise OneSignalUnknownResponse()
    remaining, completed = receipt.get("remaining"), receipt.get("completed_at")
    if remaining is None or completed is None or (type(remaining) is int and remaining > 0):
        return None
    counts = [receipt.get(field) for field in ("successful", "failed", "errored")]
    if (remaining != 0 or type(remaining) is not int or type(completed) is not int or completed <= 0
            or any(type(value) is not int or value < 0 for value in counts)):
        raise OneSignalUnknownResponse()
    successful, unsubscribed, errors = counts
    canceled = receipt.get("canceled") is True
    if successful == 0:
        outcome = "no_recipients" if not any(counts) and not canceled else "no_handoff"
    elif unsubscribed or errors or canceled or creation != "accepted":
        outcome = "partial_handoff"
    else:
        outcome = "provider_handoff"
    # Provider handoff is not a device receipt. Keep the counts and the
    # original message identifier in the authenticated provider report.
    return {"outcome": outcome, "provider_ref": message_digest(message_id),
            "provider_completed_at": completed}


def save_checkpoint(ledger, issue, state):
    saved = ledger.update(issue, state)
    if not isinstance(saved, dict) or parse(saved.get("body")) != state:
        raise RuntimeError("Push checkpoint readback did not match")


def report_delivery_reviews(ledger, issue, state):
    reviewable = {**state["delivery_receipts"], **state["delivery_holds"]}
    all_reported = True
    for event_id, receipt in reviewable.items():
        if receipt["outcome"] in {"provider_handoff", "provider_receipt_pending"} or "review_issue" in receipt:
            continue
        try:
            receipt["review_issue"] = ledger.report_delivery(event_id, receipt)
            save_checkpoint(ledger, issue, state)
        except (HTTPException, OSError, RuntimeError, ValueError, KeyError):
            # A failure issue is separate from the provider outcome and sender.
            receipt.pop("review_issue", None)
            all_reported = False
    if not all_reported:
        print("CoL push review notice pending; retained for recovery.", file=sys.stderr)
    return all_reported


def event_packet(app_id, event):
    return payload(app_id, event["message"], event["idempotency_key"], title=event["title"], url=event["url"])


def shelve_delivery(state, batch, event, outcome, now, checked=False):
    state["delivery_holds"][event["event_id"]] = {
        "app_id": batch.get("app_id"), "created_at": batch["created_at"], "event": event,
        "outcome": outcome, "last_checked_at": now.isoformat() if checked else "",
        "create_run": event.get("create_run") or os.getenv("GITHUB_RUN_ID", ""),
    }


def finish_delivery(state, event, receipt, hold=None):
    event_id = event["event_id"]
    completed = {**receipt, "create_run": event.get("create_run") or (hold or {}).get("create_run", "")}
    if hold and "review_issue" in hold:
        completed["review_issue"] = hold["review_issue"]
    state["delivery_receipts"][event_id] = completed
    state["delivery_holds"].pop(event_id, None)
    if receipt["outcome"] in {"provider_handoff", "partial_handoff"}:
        state["seen_events"] = sorted(set(state["seen_events"]) | {event_id})


def process_reservations(ledger, issue, state, current, current_hash, commit, app_id, key, now, published=False):
    batch = state["pending"]
    same_publication = batch["digest"] == current_hash
    bound_app = batch.get("app_id") == app_id
    new_reservation = batch.get("reservation_version") == 1
    for event in batch["events"]:
        event_id = event["event_id"]
        if (event_id in state["delivery_receipts"] or event_id in state["delivery_holds"]
                or event_id in state["seen_events"]):
            continue
        if event.get("provider_ref"):
            outcome = "provider_receipt_pending" if bound_app else "provider_app_binding_changed"
            shelve_delivery(state, batch, event, outcome, now)
            continue
        if not new_reservation or event.get("create_run") is not None:
            shelve_delivery(state, batch, event, "create_unconfirmed", now)
            continue
        if not same_publication:
            # This reservation version records a Create attempt before the request.
            # A proven unused key can be discarded and the new public data re-evaluated.
            continue
        if not bound_app or not key_is_fresh(batch["created_at"], now=now):
            shelve_delivery(state, batch, event, "reservation_outside_safe_scope", now)
            continue
        if not published:
            if not verify.same_public_register(current, commit, attempts=2, pause=4):
                raise RuntimeError("Public CoL register has not caught up to the commit")
            published = True
        event["create_run"] = os.getenv("GITHUB_RUN_ID", "")
        save_checkpoint(ledger, issue, state)  # durable attempt before the only POST
        packet = event_packet(app_id, event)
        try:
            creation, message_id = create_message(key, packet)
        except PROVIDER_ERRORS:
            shelve_delivery(state, batch, event, "create_unconfirmed", now)
            save_checkpoint(ledger, issue, state)
            continue
        if creation == "no_recipients":
            finish_delivery(state, event, {"outcome": creation})
            save_checkpoint(ledger, issue, state)
            continue

        event.update(provider_ref=message_digest(message_id), create_outcome=creation)
        save_checkpoint(ledger, issue, state)  # confirmed provider reference before any GET
        try:
            receipt = delivery_outcome(key, packet, message_id, creation)
        except PROVIDER_ERRORS:
            shelve_delivery(state, batch, event, "provider_report_unavailable", now, checked=True)
        else:
            if receipt is None:
                shelve_delivery(state, batch, event, "provider_receipt_pending", now, checked=True)
            else:
                finish_delivery(state, event, receipt)
        save_checkpoint(ledger, issue, state)

    state["pending"] = None
    if same_publication:
        state["last_digest"] = batch["digest"]
        outcomes = {(state["delivery_receipts"].get(event["event_id"])
                     or state["delivery_holds"].get(event["event_id"])
                     or {"outcome": "provider_handoff"})["outcome"] for event in batch["events"]}
        if outcomes == {"provider_handoff"}:
            state["last_result"] = "provider_handoff"
        elif outcomes <= {"provider_receipt_pending", "provider_handoff"}:
            state["last_result"] = "provider_receipt_pending"
        else:
            state["last_result"] = "delivery_review_required"
    save_checkpoint(ledger, issue, state)


def recover_held_receipts(ledger, issue, state, app_id, key, now):
    candidates = []
    for event_id, hold in state["delivery_holds"].items():
        if not hold["event"].get("provider_ref"):
            continue  # unresolved Create stays reserved for exact owner reconciliation
        if hold["app_id"] != app_id or not key_is_fresh(hold["created_at"], now=now):
            outcome = ("provider_app_binding_changed" if hold["app_id"] != app_id
                       else "provider_report_expired")
            if hold["outcome"] != outcome:
                hold["outcome"] = outcome
                save_checkpoint(ledger, issue, state)
        elif hold["last_checked_at"] != now.isoformat():
            candidates.append((event_id, hold))
    candidates.sort(key=lambda entry: entry[1]["last_checked_at"])
    reconciled = 0
    for _, hold in candidates[:RECOVERY_READS_PER_RUN]:
        event = hold["event"]
        hold["last_checked_at"] = now.isoformat()
        try:
            message_id = recover_message_id(key, app_id, event["provider_ref"])
            receipt = delivery_outcome(key, event_packet(app_id, event), message_id, event["create_outcome"])
        except PROVIDER_ERRORS:
            hold["outcome"] = "provider_report_unavailable"
        else:
            if receipt is None:
                reserved = dt.datetime.fromisoformat(hold["created_at"].replace("Z", "+00:00"))
                if now - reserved >= REPORT_WAIT:
                    hold["outcome"] = "provider_report_overdue"
            else:
                finish_delivery(state, event, receipt, hold)
                reconciled += 1
        save_checkpoint(ledger, issue, state)
    return reconciled


def historical(commit):
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        return None
    p = subprocess.run(["git", "show", commit + ":data/celebration.json"], cwd=ROOT,
                       text=True, capture_output=True, check=False)
    return json.loads(p.stdout) if p.returncode == 0 else None


def seed_state(current, commit):
    return {"version": 2, "mode": "live", "last_digest": digest(current),
            "last_commit": commit, "pending": None, "seen_events": known_passings(current),
            "not_before": dt.datetime.now(ZoneInfo("America/Toronto")).date().isoformat(),
            "last_result": "seeded"}


def verified_reissue_receipt(event):
    return (event["result"] == "accepted" and event.get("create_outcome") == "accepted"
            and valid_message_id(event.get("message_id"))
            and str(event.get("create_run", "")).isdecimal()
            and str(event.get("result_run", "")).isdecimal())


def reissue_complete(record):
    events = record["events"]
    return ("original" in record and tuple(event["event_id"] for event in events) == HELD_REISSUE_ORDER
            and all(verified_reissue_receipt(event) for event in events)
            and len({event["message_id"].lower() for event in events}) == 2)


def live(current, commit, app_id, api_key, ledger, confirmations=()):
    issue = ledger.find()
    state = parse(issue["body"]) if issue else None
    current_hash = digest(current)
    if state and state["version"] == 1 and state.get("pending"):
        raise RuntimeError("Legacy pending notification requires review; no broadcast")
    if state is None or state["version"] == 1:
        if not verify.same_public_register(current, commit, attempts=2, pause=4):
            raise RuntimeError("Cannot seed push checkpoint until public CoL data matches")
        seeded = seed_state(current, commit)
        ledger.update(issue, seeded) if issue else ledger.create(seeded)
        return "seeded_without_sending"
    if not isinstance(state.get("seen_events"), list) or not state.get("not_before"):
        raise RuntimeError("Invalid event checkpoint")
    pending = state.get("pending")
    reissue = state.get(HELD_REISSUE)
    if reissue is not None and (not reissue_complete(reissue)
                                or not set(HELD_REISSUE_ORDER).issubset(state["seen_events"])):
        return "pending_held_for_review"
    if pending and any(
            hashlib.sha256(event["idempotency_key"].lower().encode()).hexdigest() in HELD_PUSH_KEYS
            for event in pending["events"]):
        return "pending_held_for_review"
    receipts = state.setdefault("delivery_receipts", {})
    holds = state.setdefault("delivery_holds", {})
    now = dt.datetime.now(dt.timezone.utc)
    result = "no_change"
    if pending is not None:
        process_reservations(ledger, issue, state, current, current_hash, commit, app_id, api_key, now)
        if pending["digest"] == current_hash:
            result = state["last_result"]

    if state["last_digest"] != current_hash:
        if not verify.same_public_register(current, commit, attempts=2, pause=4):
            raise RuntimeError("Public CoL register has not caught up to the commit")
        previous = historical(state.get("last_commit"))
        excluded = set(state["seen_events"]) | receipts.keys() | holds.keys()
        events = event_notifications(previous, current, excluded, state["not_before"],
                                     confirmations=confirmations)
        if events:
            state["pending"] = {
                "digest": current_hash, "commit": commit, "app_id": app_id,
                "created_at": now.isoformat(), "reservation_version": 1,
                "events": [{**event, "idempotency_key": str(uuid.uuid4())} for event in events],
            }
            save_checkpoint(ledger, issue, state)
            process_reservations(ledger, issue, state, current, current_hash, commit, app_id, api_key, now,
                                 published=True)
            result = state["last_result"]
        else:
            result = "no_confirmed_new_events"
    recovered = recover_held_receipts(ledger, issue, state, app_id, api_key, now)
    if not report_delivery_reviews(ledger, issue, state) and result == "no_change":
        return "review_notice_pending"
    if recovered and result in {"no_change", "provider_receipt_pending", "no_confirmed_new_events"}:
        return "held_receipts_reconciled"
    if result in {"no_change", "provider_receipt_pending"} and any(
            hold["outcome"] != "provider_receipt_pending" for hold in holds.values()):
        return "delivery_review_required"
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", choices=["check", "pilot-test"], default="check")
    args = parser.parse_args()
    mode = os.getenv("COL_PUSH_DELIVERY_MODE", "off")
    if mode not in ("pilot", "live"):
        print("Web push inactive; no messages sent.")
        return 0
    cfg = json.loads((ROOT / "data/col-push-config.json").read_text(encoding="utf-8"))
    app_id = configuration(cfg, "pilot" if mode == "pilot" else "public")
    secret = os.getenv("COL_PUSH_ONESIGNAL_API_KEY")
    if mode == "pilot":
        if args.action != "pilot-test":
            print("Pilot mode accepts only an explicit manual test; no messages sent.")
            return 0
        recipients = json.loads(os.getenv("COL_PUSH_TEST_SUBSCRIPTION_IDS") or "[]")
        test = payload(app_id, "Stammtisch CoL pilot test. Public notifications are still off.",
                       str(uuid.uuid4()), recipients)
        result = send(secret, test)
        # An HTTP 200 no-send or partial recipient failure is not a passed pilot.
        # Physical reception and click-through still require device confirmation.
        if result == "accepted_partial":
            raise OneSignalPartialDelivery("Pilot was not accepted for all test devices")
        if result != "accepted":
            raise RuntimeError("Pilot was not accepted for all test devices")
        print("Pilot send status: " + result)
        return 0
    if os.getenv("COL_PUSH_LIVE_APPROVED") != "true" or args.action == "pilot-test":
        raise ValueError("Public CoL push has not been separately approved")
    current = json.loads((ROOT / "data/celebration.json").read_text(encoding="utf-8"))
    confirmations = json.loads((ROOT / "data/celebration-confirmations.json").read_text(encoding="utf-8"))
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    state = Ledger(os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GH_TOKEN", ""))
    print("CoL push result: " + live(current, commit, app_id, secret, state, confirmations=confirmations))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("CoL push stopped safely: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)

