"""Members-only Club reminders through the existing OneSignal app."""
import argparse
import datetime as dt
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid
from urllib.request import urlopen

ROOT = pathlib.Path(__file__).resolve().parents[1]
MARKER = "<!-- stammtisch-observance-reminders-v1 -->"
TITLE = "[Automation] Club Observance reminder receipts"
SITE = "https://stammtischbrewery.com/history.html"
MEMBERS = {"fish", "marc", "matt", "ken", "jamie", "jerome"}
SLOT = re.compile(r"(christisch|assembly):20[0-9]{2}:(month|fortnight|catch-up)")
OUTCOMES = {"reserved_no_retry", "accepted", "accepted_partial", "no_recipients", "unknown"}

spec = importlib.util.spec_from_file_location("col_transport", ROOT / "scripts/col-push-delivery.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


def verified_audience(raw, app_id, now):
    """The private owner-maintained record carries all six affirmative/declined decisions."""
    document = json.loads(raw)
    if not isinstance(document, dict) or document.get("appId") != app_id:
        raise ValueError("Unverified reminder audience")
    records = document.get("members")
    if not isinstance(records, list) or len(records) != len(MEMBERS):
        raise ValueError("Incomplete reminder audience")
    people, subscriptions = set(), []
    for record in records:
        if (not isinstance(record, dict) or record.get("member") not in MEMBERS or
                record["member"] in people or record.get("decision") not in ("opted-in", "declined")):
            raise ValueError("Unverified member decision")
        people.add(record["member"])
        confirmed = dt.datetime.fromisoformat(record["verifiedAt"])
        if confirmed.tzinfo is None or confirmed > now:
            raise ValueError("Unverified reminder consent timestamp")
        ids = record.get("webSubscriptions")
        if not isinstance(ids, list) or (bool(ids) != (record["decision"] == "opted-in")):
            raise ValueError("Unverified reminder devices")
        if any(not isinstance(value, str) or not transport.UUID.fullmatch(value) for value in ids):
            raise ValueError("Unverified reminder device")
        subscriptions.extend(value.lower() for value in ids)
    if people != MEMBERS or not subscriptions or len(subscriptions) != len(set(subscriptions)):
        raise ValueError("Incomplete or ambiguous reminder audience")
    return sorted(subscriptions)


class Receipts(transport.Ledger):
    """Same GitHub receipt store pattern, in a distinct automation-owned issue."""

    def find(self):
        found = []
        for page in range(1, 22):
            issues = transport.api(self.url + f"/issues?state=all&per_page=100&page={page}", self.token)
            found.extend(item for item in issues if item.get("title") == TITLE
                         and item.get("user", {}).get("login") == "github-actions[bot]"
                         and "pull_request" not in item)
            if len(issues) < 100:
                break
        else:
            raise ValueError("Reminder receipt history is incomplete")
        if len(found) > 1:
            raise ValueError("Ambiguous reminder receipt history")
        return found[0] if found else None

    def save(self, issue, slots):
        body = MARKER + "\n" + json.dumps(slots, sort_keys=True, indent=2) + "\n"
        target = "/issues" if issue is None else "/issues/" + str(issue["number"])
        payload = {"title": TITLE, "body": body} if issue is None else {"body": body}
        saved = transport.api(self.url + target, self.token, payload, "POST" if issue is None else "PATCH")
        verified = transport.api(self.url + "/issues/" + str(saved["number"]), self.token)
        if self.slots(verified) != slots:
            raise ValueError("Reminder receipt write could not be verified")
        return verified

    @staticmethod
    def slots(issue):
        if issue is None:
            return {}
        prefix = MARKER + "\n"
        body = issue.get("body", "")
        if issue.get("user", {}).get("login") != "github-actions[bot]" or not body.startswith(prefix):
            raise ValueError("Untrusted reminder receipt history")
        slots = json.loads(body[len(prefix):])
        if not isinstance(slots, dict):
            raise ValueError("Invalid reminder receipt history")
        for slot, receipt in slots.items():
            if (not SLOT.fullmatch(slot) or not isinstance(receipt, dict) or
                    receipt.get("result") not in OUTCOMES or
                    not transport.valid_message_id(receipt.get("key")) or
                    (receipt.get("result") in ("accepted", "accepted_partial") and
                     not transport.valid_message_id(receipt.get("message")))):
                raise ValueError("Invalid reminder receipt")
        return slots


def delivery_payload(event, app_id, subscriptions, key, instant):
    return {
        "app_id": app_id, "target_channel": "push", "idempotency_key": key,
        "name": "Stammtisch Club Observance reminder", "headings": {"en": event["title"]},
        "contents": {"en": event["text"]}, "url": SITE + "#" + event["anchor"],
        "include_subscription_ids": subscriptions, "isAnyWeb": True,
        "isIos": False, "isAndroid": False, "isHuawei": False, "isWP_WNS": False, "isAdm": False,
        "ttl": min(86400, max(1, int((event["starts"] - instant) / 1000))),
    }


def deliver(events, ledger, app_id, audience, create, check_public, clock):
    issue = ledger.find()
    slots = ledger.slots(issue)
    for event in events:
        slot = event["id"]
        if not SLOT.fullmatch(slot) or event.get("anchor") not in ("christisch", "assembly-observance"):
            raise ValueError("Unqualified reminder slot")
        if slot in slots:
            if slots[slot]["result"] != "accepted":
                raise ValueError("Existing reminder requires receipt reconciliation")
            continue
        if not event["opens"] <= clock() < min(event["closes"], event["starts"]):
            continue
        check_public(event)
        key = str(uuid.uuid4())
        slots[slot] = {"key": key, "result": "reserved_no_retry",
                       "reservedAt": dt.datetime.now(dt.timezone.utc).isoformat()}
        issue = ledger.save(issue, slots)
        instant = clock()
        if not event["opens"] <= instant < min(event["closes"], event["starts"]):
            raise ValueError("Reminder window closed before dispatch")
        result, message = create(delivery_payload(event, app_id, audience, key, instant))
        if result not in OUTCOMES - {"reserved_no_retry"}:
            raise ValueError("Unrecognized reminder result")
        slots[slot] = {**slots[slot], "result": result,
                       "recordedAt": dt.datetime.now(dt.timezone.utc).isoformat()}
        if transport.valid_message_id(message):
            slots[slot]["message"] = message
        issue = ledger.save(issue, slots)
        if result != "accepted":
            raise ValueError("Reminder needs provider reconciliation")
        print("Provider accepted Club reminder slot " + slot + ".")


def public_read(url, maximum):
    with urlopen(url, timeout=15) as response:
        if response.geturl() != url:
            raise ValueError("Unexpected public redirect")
        value = response.read(maximum + 1)
    if len(value) > maximum:
        raise ValueError("Public reminder source exceeded its bound")
    return value


def check_public(event):
    rendered = public_read(SITE, 300000).decode("utf-8")
    if 'id="' + event["anchor"] + '"' not in rendered:
        raise ValueError("The destination is absent from the public site")
    asset = event.get("calendarFile", "observance-schedule.mjs")
    if event["anchor"] == "assembly-observance" and not re.fullmatch(r"assembly-20[0-9]{2}\.ics", asset):
        raise ValueError("Unknown Assembly calendar source")
    if event["anchor"] == "christisch" and asset != "observance-schedule.mjs":
        raise ValueError("Unknown Christisch calendar source")
    deployed = public_read(SITE.rsplit("/", 1)[0] + "/" + asset, 30000)
    if deployed.replace(b"\r\n", b"\n") != (ROOT / asset).read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError("The live calendar does not match the reminder schedule")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catch-up", action="store_true")
    args = parser.parse_args()
    action = ["catch-up"] if args.catch_up else []
    plan = subprocess.run(["node", "scripts/observance-reminder-plan.mjs", *action],
                          cwd=ROOT, capture_output=True, check=True)
    events = json.loads(plan.stdout)
    if not events:
        print("No current Club Observance reminder is due.")
        return
    cfg = json.loads((ROOT / "data/col-push-config.json").read_text(encoding="utf-8"))
    app_id = transport.configuration(cfg, "public")
    protected = os.getenv("CLUB_OBSERVANCE_AUDIENCE")
    key = os.getenv("COL_PUSH_ONESIGNAL_API_KEY")
    if not protected or not key:
        raise ValueError("No verified Club reminder audience is configured")
    audience = verified_audience(protected, app_id, dt.datetime.now(dt.timezone.utc))
    ledger = Receipts(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    deliver(events, ledger, app_id, audience, lambda data: transport.create_message(key, data),
            check_public, lambda: time.time_ns() // 1_000_000)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Provider exceptions may embed the authorization header or subscription details.
        print("Club reminder stopped safely: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
