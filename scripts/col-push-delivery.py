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
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen

ROOT = pathlib.Path(__file__).resolve().parents[1]
TITLE = "[Automation] Celebration push delivery checkpoint"
MARKER = "<!-- stammtisch-col-push-ledger-v1 -->"
BASE = "https://api.onesignal.com/notifications"
LINK = "https://stammtischbrewery.com/celebration.html"
UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
# SHA-256 fingerprints of the two original idempotency keys held in issue #378.
HELD_PUSH_KEYS = frozenset({
    "5f1b573b48c78b26def5a81dc9f73cb9230488f2322ed965436da30151fa647f",
    "fea4310a19323f1b96d6e348160b4dbdcbc7ffd0cb810fbf5e5c0a5cfce38cdc",
})
HELD_BATCH_DIGEST = "cb076bef01ceace558346ef4afd5eff629d10ff1779fd864ca25134005d189ca"
HELD_BATCH_CREATED = "2026-12-02T07:05:15.168022+00:00"
HELD_BATCH_RECOVERY_RUN = "46900024059"
HELD_HISTORY_SINCE = dt.datetime(2026, 12, 2, 7, 5, 14, tzinfo=dt.timezone.utc)
HELD_REISSUE = "held_378_reissue"
HELD_REISSUE_ORDER = ("michael caine:1933-03-14", "warren buffett:1930-08-30")


class OneSignalUnknownResponse(RuntimeError):
    """The provider response did not establish an outcome."""

    def __init__(self):
        super().__init__("Unexpected OneSignal response; review required")


class OneSignalPartialDelivery(RuntimeError):
    """The provider created a message but reported recipient errors."""


class OneSignalHistoryUnavailable(RuntimeError):
    """The provider list did not establish complete history for the held window."""


class OneSignalPriorMatch(RuntimeError):
    """Provider history contains a possible match for an alert in the held pair."""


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
            if sum(p["points"] for p in member["picks"] if p.get("counted")) != member["score"]:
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
        events.append({"event_id": key, "title": "Celebration of Life: " + person["name"],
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
        self.token = token

    def find(self):
        for page in range(1, 22):
            values = api(self.url + f"/issues?state=open&per_page=100&page={page}", self.token)
            for issue in values:
                if issue.get("title") == TITLE and "pull_request" not in issue:
                    return issue
            if len(values) < 100:
                break
        return None

    def create(self, state):
        return api(self.url + "/issues", self.token,
                   {"title": TITLE, "body": body(state)}, "POST")

    def update(self, issue, state):
        return api(self.url + "/issues/" + str(issue["number"]), self.token,
                   {"body": body(state)}, "PATCH")


def configuration(cfg, mode):
    if (cfg.get("schemaVersion") != 1 or cfg.get("mode") != mode or
            cfg.get("audience") != "any_visitor_who_opts_in" or
            cfg.get("source") != "celebration_of_life_only" or
            not UUID.fullmatch(cfg.get("oneSignalAppId", ""))):
        raise ValueError("Website notification configuration is not authorised")
    return cfg["oneSignalAppId"]


def payload(app_id, text, key, recipients="public", title="Stammtisch CoL pilot test", url=LINK,
            *, held_recovery=False):
    data = {"app_id": app_id, "target_channel": "push", "idempotency_key": key,
            "name": "Stammtisch CoL published update",
            "headings": {"en": title},
            "contents": {"en": text}, "url": url, "ttl": 86400}
    if recipients == "public":
        # The existing recovery fingerprint covers the original request body.
        data["included_segments"] = ["Subscribed Users" if held_recovery else "Total Subscriptions"]
        if not held_recovery:
            data.update(isAnyWeb=True, isIos=False, isAndroid=False, isHuawei=False, isWP_WNS=False, isAdm=False)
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
    with urlopen(req, timeout=25) as response:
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


def verify_created_message(key, data, message_id):
    if not valid_message_id(message_id):
        raise OneSignalUnknownResponse()
    request = Request(f"{BASE}/{message_id}?app_id={data['app_id']}", headers={
        "Authorization": "Key " + key, "Accept": "application/json",
        "User-Agent": "Stammtisch-CoL-Push/1.0"})
    with urlopen(request, timeout=25) as response:
        try:
            receipt = json.loads(response.read(1000000))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise OneSignalUnknownResponse() from None
    if (not isinstance(receipt, dict) or receipt.get("id") != message_id
            or receipt.get("app_id") != data["app_id"] or receipt.get("canceled")
            or receipt.get("headings") != data["headings"] or receipt.get("contents") != data["contents"]):
        raise OneSignalUnknownResponse()


def require_clear_reissue_history(key, app_id, events):
    # OneSignal's unfiltered offset-zero page sorts by creation time (queued_at),
    # including messages that have yet to send. Require the whole page set to fit.
    since = HELD_HISTORY_SINCE
    started = dt.datetime.now(dt.timezone.utc)
    if not dt.timedelta(0) <= started - since < dt.timedelta(days=30):
        raise OneSignalHistoryUnavailable("The original window is outside provider retention")
    request = Request(f"{BASE}?app_id={app_id}&limit=50&offset=0", headers={
        "Authorization": "Key " + key, "Accept": "application/json",
        "User-Agent": "Stammtisch-CoL-Push/1.0"})
    try:
        with urlopen(request, timeout=25) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise OneSignalHistoryUnavailable("Provider history is too large to verify")
        page = json.loads(raw)
    except (OSError, ValueError):
        raise OneSignalHistoryUnavailable("Provider history could not be read") from None
    checked = dt.datetime.now(dt.timezone.utc)
    if checked < started or checked - since >= dt.timedelta(days=30):
        raise OneSignalHistoryUnavailable("Provider retention did not cover the lookup")
    if not isinstance(page, dict):
        raise OneSignalHistoryUnavailable("Provider history is not a collection")
    records = page.get("notifications")
    if (not isinstance(records, list) or len(records) > 50 or page.get("errors")
            or type(page.get("total_count")) is not int or page["total_count"] != len(records)
            or type(page.get("offset")) is not int or page["offset"] != 0
            or type(page.get("limit")) is not int or page["limit"] != 50
            or page.get("time_offset") or page.get("next_time_offset")):
        raise OneSignalHistoryUnavailable("Complete first-page history could not be verified")

    # Also inspect older retained rows. A previously queued message can still
    # send inside the incident window even if its creation time was earlier.
    titles_and_bodies = {unicodedata.normalize("NFKC", event[field]).strip().casefold()
                        for event in events for field in ("title", "message")}
    names = [re.compile(r"(?<!\w)" + re.escape(event["event_id"].rsplit(":", 1)[0]) + r"(?!\w)")
             for event in events]
    event_ids = {event["event_id"] for event in events}
    links = {event["url"] for event in events}
    anchors = {link.rsplit("#", 1)[-1] for link in links}
    seen = set()
    previous_time = int(checked.timestamp())
    possible_match = False
    for record in records:
        if not isinstance(record, dict):
            raise OneSignalHistoryUnavailable("A provider record could not be verified")
        message_id, queued_at = record.get("id"), record.get("queued_at")
        if (record.get("app_id") != app_id or not valid_message_id(message_id)
                or message_id.lower() in seen or type(queued_at) is not int
                or not 0 < queued_at <= previous_time):
            raise OneSignalHistoryUnavailable("Provider scope, order, or creation time could not be verified")
        seen.add(message_id.lower())
        previous_time = queued_at
        texts = set()
        for field in ("headings", "contents"):
            translations = record.get(field)
            if translations is None:
                continue
            if not isinstance(translations, dict) or any(not isinstance(value, str) for value in translations.values()):
                raise OneSignalHistoryUnavailable("Provider message wording could not be verified")
            texts.update(unicodedata.normalize("NFKC", value).strip().casefold()
                         for value in translations.values() if value.strip())
        urls = [record[field] for field in ("url", "web_url") if record.get(field)]
        if any(not isinstance(url, str) for url in urls) or not (texts or urls):
            raise OneSignalHistoryUnavailable("Provider message identity could not be verified")
        custom = record.get("data")
        event_id = custom.get("event_id") if isinstance(custom, dict) else None
        possible_match |= (
            (isinstance(event_id, str) and event_id in event_ids)
            or bool(texts & titles_and_bodies)
            or any(pattern.search(value) for pattern in names for value in texts)
            or any(url in links or ("#" in url and url.rsplit("#", 1)[-1] in anchors) for url in urls)
        )
    match_status = "possible" if possible_match else "none"
    # OneSignal documents that View Messages excludes Journey-sent messages.
    print(f"CoL held reissue history: coverage=view_messages_excludes_journeys matches={match_status} "
          f"from={since.isoformat()} through={started.isoformat()}", flush=True)
    if possible_match:
        raise OneSignalPriorMatch("A matching notification is present in provider history")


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


def held_batch_fingerprint(pending, packets):
    identities = [event["event_id"] for event in pending["events"]]
    frozen = json.dumps([pending["commit"], pending["digest"], identities, packets],
                        sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(frozen).hexdigest()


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


def persist_reissue(ledger, issue, state):
    ledger.update(issue, state)
    readback = ledger.find()
    if not readback or readback.get("number") != issue["number"] or parse(readback["body"]) != state:
        raise RuntimeError("The reissue checkpoint could not be read back")


def reissue_held_batch(current, commit, app_id, api_key, ledger, issue, state, run_id):
    if not issue or issue.get("number") != 18 or not state or state["version"] != 2:
        raise RuntimeError("The exact held batch is unavailable")
    reissue = state.get(HELD_REISSUE)
    archived = reissue is not None and "original" in reissue
    pending = reissue["original"] if archived else state.get("pending")
    if (not pending or pending["created_at"] != HELD_BATCH_CREATED
            or pending.get("recovery_run") != HELD_BATCH_RECOVERY_RUN):
        raise RuntimeError("The exact held batch is unavailable")
    if not isinstance(state.get("seen_events"), list) or not state.get("not_before"):
        raise RuntimeError("The reissue checkpoint could not be verified")
    events = pending["events"]
    old_keys = {event["idempotency_key"].lower() for event in events}
    identities = {event["event_id"] for event in events}
    if (len(events) != 2 or identities != set(HELD_REISSUE_ORDER)
            or {hashlib.sha256(key.encode()).hexdigest() for key in old_keys} != HELD_PUSH_KEYS
            or any(event["result"] != "no_recipients" for event in events)):
        raise RuntimeError("The original no-recipient pair has changed")
    original_packets = [payload(app_id, event["message"], event["idempotency_key"],
                                title=event["title"], url=event["url"], held_recovery=True)
                        for event in events]
    if held_batch_fingerprint(pending, original_packets) != HELD_BATCH_DIGEST:
        raise RuntimeError("The original app or packets could not be verified")
    seen = set(state["seen_events"])
    if (archived and not identities.issubset(seen)) or (not archived and identities.intersection(seen)):
        raise RuntimeError("The original event acknowledgements do not match the recovery state")
    by_id = {event["event_id"]: event for event in events}
    events = [by_id[event_id] for event_id in HELD_REISSUE_ORDER]

    new_batch = reissue is None
    receipt_only = not new_batch and all(r["result"] == "accepted" for r in reissue["events"])
    if not receipt_only and (not api_key or digest(current) != pending["digest"]
                             or not identities.issubset(known_passings(current))
                             or not verify.same_public_register(current, commit, attempts=2, pause=4)):
        raise RuntimeError("The live register or credential does not match the held batch")
    if new_batch:
        require_clear_reissue_history(api_key, app_id, events)
        reissue = {"created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "reserved_run": run_id,
                   "events": [{"event_id": event["event_id"], "idempotency_key": str(uuid.uuid4()),
                               "result": None} for event in events]}
    reservations = reissue["events"]
    if [r["event_id"] for r in reservations] != [e["event_id"] for e in events]:
        raise RuntimeError("The new reservations do not match the held pair")
    keys = [r["idempotency_key"] for r in reservations]
    normalized_keys = {key.lower() for key in keys}
    if (len(normalized_keys) != 2 or old_keys.intersection(normalized_keys)
            or any(not UUID.fullmatch(key) or uuid.UUID(key).version != 4 for key in keys)):
        raise RuntimeError("The reserved reissue keys could not be verified")
    packets = [payload(app_id, event["message"], key, title=event["title"], url=event["url"])
               for event, key in zip(events, keys, strict=True)]
    packet_digest = held_batch_fingerprint(pending, [reissue["created_at"], packets])
    if new_batch:
        reissue["packet_digest"] = packet_digest
        state[HELD_REISSUE] = reissue
        persist_reissue(ledger, issue, state)
    if reissue["packet_digest"] != packet_digest:
        raise RuntimeError("The reserved reissue packets changed")
    accepted = [r for r in reservations if r["result"] == "accepted"]
    message_ids = [r["message_id"] for r in reservations if "message_id" in r]
    if (any(not verified_reissue_receipt(r) for r in accepted)
            or any(not valid_message_id(msg) for msg in message_ids)
            or len({msg.lower() for msg in message_ids}) != len(message_ids)):
        raise RuntimeError("The recorded reissue receipts could not be verified")
    if archived:
        if not reissue_complete(reissue):
            raise RuntimeError("The archived reissue has incomplete receipts")
        return "held_reissue_already_complete"
    if any(r["result"] not in (None, "accepted") for r in reservations):
        raise RuntimeError("Reissue is held after an unresolved provider result")
    if not receipt_only and not key_is_fresh(reissue["created_at"]):
        raise RuntimeError("The reserved reissue retry window has expired")
    for reservation, packet in zip(reservations, packets, strict=True):
        if reservation["result"] == "accepted":
            continue
        if "message_id" not in reservation:
            outcome, message_id = create_message(api_key, packet)
            if message_id is not None:
                reservation.update(message_id=message_id, create_outcome=outcome, create_run=run_id)
            if outcome != "accepted":
                reservation.update(result=outcome, result_run=run_id)
            # Once Create returns an ID, keep it on the reservation before View.
            persist_reissue(ledger, issue, state)
            if outcome != "accepted":
                raise RuntimeError("Reissue is held after an unresolved provider result")
        if reservation.get("create_outcome") != "accepted":
            raise RuntimeError("The stored Create receipt requires review")
        verify_created_message(api_key, packet, reservation["message_id"])
        reservation["result"] = "accepted"
        reservation["result_run"] = run_id
        # Do not attempt the next alert until this verified acceptance is durable.
        persist_reissue(ledger, issue, state)

    # Move the original receipt intact and disarm reissue in the same ledger update.
    reissue["original"] = pending
    if not reissue_complete(reissue):
        raise RuntimeError("Both exact reissue receipts must verify before archival")
    state["seen_events"] = sorted(set(state["seen_events"]) | identities)
    state.update({"pending": None, "last_result": "accepted"})
    persist_reissue(ledger, issue, state)
    return "held_reissue_both_provider_receipts_verified"


def live(current, commit, app_id, api_key, ledger, confirmations=(), *, reissue_run=None):
    issue = ledger.find()
    state = parse(issue["body"]) if issue else None
    if reissue_run is not None:
        return reissue_held_batch(current, commit, app_id, api_key, ledger, issue, state, reissue_run)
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
    if reissue is not None and not reissue_complete(reissue):
        return "pending_held_for_review"
    if pending and any(
            hashlib.sha256(event["idempotency_key"].lower().encode()).hexdigest() in HELD_PUSH_KEYS
            for event in pending["events"]):
        return "pending_held_for_review"
    if state["last_digest"] == current_hash and pending is None:
        return "no_change"
    if not verify.same_public_register(current, commit, attempts=2, pause=4):
        raise RuntimeError("Public CoL register has not caught up to the commit")
    if pending and pending["digest"] != current_hash:
        raise RuntimeError("New publication superseded an unacknowledged push; review before retry")
    if pending is None:
        previous = historical(state.get("last_commit"))
        events = event_notifications(previous, current, set(state["seen_events"]), state["not_before"],
                                     confirmations=confirmations)
        if not events:
            # Keep undecided new events eligible when their allocations become
            # confirmed. Do not advance the baseline past an unfinished event.
            # Ordinary corrections of already-known deaths remain suppressed by
            # the permanent seen set and the previous baseline.
            return "no_confirmed_new_events"
        pending = {"digest": current_hash, "commit": commit,
                   "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                   "events": [{**event, "idempotency_key": str(uuid.uuid4()), "result": None}
                              for event in events]}
        state["pending"] = pending
        ledger.update(issue, state)  # stable UUID per event BEFORE any send
    if not key_is_fresh(pending["created_at"]):
        raise RuntimeError("Pending push older than safe idempotency retry window")
    results = []
    for event in pending["events"]:
        if not event.get("result"):
            result = send(api_key, payload(app_id, event["message"], event["idempotency_key"],
                                           title=event["title"], url=event["url"]))
            if result == "accepted_partial":
                raise OneSignalPartialDelivery("Partial event delivery requires review")
            event["result"] = result
            ledger.update(issue, state)
        results.append(event["result"])
        state["seen_events"] = sorted(set(state["seen_events"]) | {event["event_id"]})
    # Keep the original baseline: multiple outstanding deaths can be confirmed
    # in separate imports without losing the event whose points are still pending.
    state.update({"last_digest": current_hash, "pending": None, "last_result": results[-1]})
    ledger.update(issue, state)
    return results[-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", choices=["check", "pilot-test", "reissue-held-378"], default="check")
    args = parser.parse_args()
    mode = os.getenv("COL_PUSH_DELIVERY_MODE", "off")
    reissue_run = None
    if args.action == "reissue-held-378":
        reissue_run = os.getenv("GITHUB_RUN_ID", "")
        if (mode != "live" or os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch"
                or os.getenv("GITHUB_REF") != "refs/heads/main" or os.getenv("GITHUB_RUN_ATTEMPT") != "1"
                or os.getenv("GITHUB_REPOSITORY") != "justinpfisher/Stammtisch"
                or os.getenv("GITHUB_ACTOR") != "justinpfisher" or not reissue_run.isdecimal()):
            raise ValueError("Held reissue requires an owner-authorized main workflow dispatch")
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
    if reissue_run is not None and commit != os.getenv("GITHUB_SHA"):
        raise ValueError("Held reissue checkout changed after dispatch")
    state = Ledger(os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GH_TOKEN", ""))
    print("CoL push result: " + live(current, commit, app_id, secret, state, confirmations=confirmations,
                                    reissue_run=reissue_run))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("CoL push stopped safely: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)

