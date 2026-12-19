"""Reconcile GitHub Club-state awarded-point decisions against Sheet inputs.

One public source of truth: data/col-club-state.json. This adapter reads the
same pointsCorrections records as the browser and makes the already validated
GitHub result the *published* site data, even after future spreadsheet imports.
No extra ledger, credential, notification or database is created.
"""
import copy
import datetime as dt
import re
import unicodedata
from zoneinfo import ZoneInfo

MEMBERS = frozenset(("fish", "marc", "matt", "ken", "jamie", "jerome"))
PICK_ID = re.compile(r"^(fish|marc|matt|ken|jamie|jerome)-(?:[3-9]|[1-9][0-9]{1,3})$")

def _key(name, born):
    normalized = unicodedata.normalize("NFD", name)
    return ("".join(c for c in normalized if not unicodedata.combining(c)).lower().strip(), born)

def validated_corrections(club):
    """Validate only the correction field of an otherwise qualified Club file."""
    if not isinstance(club,dict) or club.get("schemaVersion") != 1:
        raise ValueError("Invalid GitHub Club register")
    entries = club.get("pointsCorrections", [])
    if not isinstance(entries,list) or len(entries)>200:
        raise ValueError("Invalid GitHub score correction list")
    seen = set()
    for c in entries:
        if not isinstance(c,dict) or set(c) != {
            "seasonYear","memberId","pickId","name","born","points"
        }:
            raise ValueError("Invalid GitHub score correction entry")
        if (type(c["seasonYear"]) is not int or c["seasonYear"]<2026
            or c["memberId"] not in MEMBERS or not isinstance(c["pickId"],str)
            or not PICK_ID.fullmatch(c["pickId"])
            or not c["pickId"].startswith(c["memberId"]+"-")
            or not isinstance(c["name"],str) or not 1<=len(c["name"].strip())<=160
            or not isinstance(c["born"],str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",c["born"])
            or type(c["points"]) is not int or not -1000<=c["points"]<=1000):
            raise ValueError("Invalid GitHub score correction identity")
        try:
            dt.date.fromisoformat(c["born"])
        except ValueError as exc:
            raise ValueError("Invalid GitHub score correction birth date") from exc
        k = (c["seasonYear"],c["pickId"])
        if k in seen:
            raise ValueError("Duplicate GitHub score correction")
        seen.add(k)
    return entries

def overridden_pick(entries,year,member_id,pick):
    return any(c["seasonYear"]==year and c["memberId"]==member_id
        and c["pickId"]==pick["id"] and _key(c["name"],c["born"])==_key(pick["name"],pick["born"])
        for c in entries)


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("A verified calendar date is required")
    return dt.date.fromisoformat(value)


def _toronto(stamp, source_day):
    if not isinstance(stamp, str) or not stamp.startswith(source_day + "T"):
        raise ValueError("Actual death time conflicts with the date")
    value = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("A verified death time requires its offset")
    return value.astimezone(ZoneInfo("America/Toronto"))


def member_passings(club):
    records, seen = club.get("memberPassings", []), set()
    if not isinstance(records, list) or len(records) > len(MEMBERS):
        raise ValueError("Invalid member passing register")
    for record in records:
        if (not isinstance(record, dict) or not {"memberId", "diedOn", "age"} <= record.keys()
                or record.keys() - {"memberId", "diedOn", "age", "diedAt"}
                or record["memberId"] not in MEMBERS or record["memberId"] in seen
                or type(record["age"]) is not int or not 18 <= record["age"] <= 130):
            raise ValueError("Invalid or duplicate member passing record")
        _day(record["diedOn"])
        if "diedAt" in record:
            _toronto(record["diedAt"], record["diedOn"])
        seen.add(record["memberId"])
    return records


def competition_year_for_member(record):
    day = _day(record["diedOn"])
    instant = _toronto(record["diedAt"], record["diedOn"]) if "diedAt" in record else None
    if instant:
        day = instant.date()
    if day.year < 2027:
        return day.year
    first_day = dt.date(day.year, 1, 1)
    renewal = first_day + dt.timedelta(days=(4 - first_day.weekday()) % 7 + 14)
    if day < renewal or (day == renewal and (not instant or instant.hour < 20)):
        return day.year - 1
    return day.year


def check_frozen_roster(existing, candidate, club):
    """After the first member passing, only a celebrity passing may vacate a slot."""
    if not any(_day(record["diedOn"]) <= _day(candidate["asOf"]) for record in member_passings(club)):
        return
    by_member = {m["id"]: m for m in candidate["members"]}
    for member in existing["members"]:
        previous = {p["pick"]: p for p in member["picks"] if type(p["pick"]) is int}
        current = {p["pick"]: p for p in by_member[member["id"]]["picks"] if type(p["pick"]) is int}
        if (any(slot not in previous or _key(p["name"], p["born"]) !=
                _key(previous[slot]["name"], previous[slot]["born"]) for slot, p in current.items())
                or any(slot not in current and not (p.get("counted") or p.get("actualDeathDate") or
                       (p.get("dateSource") or {}).get("dateOfPassing")) for slot, p in previous.items())):
            raise ValueError("Annual redraft ended after the first member passing")


def whole_days_between(left, right):
    return max(0, (right - left).days - 1)


def longest_prior_drought(first_day, renewal_day, dated_passings, include_open):
    """Calculate a prior benchmark from the verified competition window."""
    start, renewal = _day(first_day), _day(renewal_day)
    dates = sorted({_day(value) for value in dated_passings})
    if renewal <= start or not dates or any(day < start or day > renewal for day in dates):
        raise ValueError("Verified prior-season drought boundaries are required")
    windows = list(zip([start, *dates[:-1]], dates))
    if include_open:
        windows.append((dates[-1], renewal))
    return max(whole_days_between(left, right) for left, right in windows)


def drought_season(club, year):
    seasons = club.get("droughtSeasons", [])
    if not isinstance(seasons, list) or len(seasons) > 50:
        raise ValueError("Invalid drought policy register")
    seen = set()
    for season in seasons:
        if (not isinstance(season, dict) or set(season) != {"seasonYear", "firstDay", "thresholdDays", "endings"}
                or type(season["seasonYear"]) is not int or season["seasonYear"] < 2026
                or season["seasonYear"] in seen or type(season["thresholdDays"]) is not int
                or not 1 <= season["thresholdDays"] <= 366 or not isinstance(season["endings"], list)
                or len(season["endings"]) > 32 or _day(season["firstDay"]).year != season["seasonYear"]):
            raise ValueError("Invalid or duplicate drought season")
        ending_days = set()
        for ending in season["endings"]:
            if (not isinstance(ending, dict) or set(ending) != {"diedOn", "name", "born"}
                    or not isinstance(ending["name"], str) or not ending["name"].strip()
                    or _day(ending["diedOn"]) in ending_days):
                raise ValueError("Invalid or duplicate drought ending decision")
            ending_days.add(_day(ending["diedOn"]))
            _day(ending["born"])
        seen.add(season["seasonYear"])
    chosen = next((season for season in seasons if season["seasonYear"] == year), None)
    if chosen is None and seen and year > max(seen):
        raise ValueError("The next competition requires its verified drought benchmark")
    return chosen


def drought_events(data, first_day):
    groups = {}
    for member in data["members"]:
        for pick in member["picks"]:
            groups.setdefault(_key(pick["name"], pick["born"]), []).append((member["id"], pick))
    by_day = {}
    for identity, matches in groups.items():
        rows = [(member, pick) for member, pick in matches if pick.get("counted") or pick.get("dateOfPassing")]
        if not rows:
            continue
        dates = {p.get("actualDeathDate") or (p.get("dateSource") or {}).get("dateOfPassing")
                 for _, p in rows} - {None, ""}
        times = {p["actualDeathAt"] for _, p in rows if p.get("actualDeathAt")}
        if not dates:
            reports = [p.get("dateOfPassing") for _, p in rows]
            if all(report and _day(report)<first_day for report in reports):
                continue  # A passing cannot occur after its established Club discovery.
            return None
        if len(dates) != 1 or len(times) > 1:
            return None
        local_day = next(iter(dates))
        instant = _toronto(next(iter(times)), local_day) if times else None
        day = instant.date() if instant else _day(local_day)
        owners = [(member, p) for member, p in matches if type(p["pick"]) is int]
        if day >= first_day:
            by_day.setdefault(day, []).append((identity, owners, instant))
    return by_day


def drought_closer(candidates, choice):
    chosen = [event for event in candidates if event[0] == choice]
    if choice and len(chosen) != 1:
        raise ValueError("Recorded drought ending does not match the passing register")
    if len(candidates) == 1:
        return candidates[0]
    if all(event[2] for event in candidates) and len({e[2] for e in candidates}) == len(candidates):
        first = min(candidates, key=lambda event: event[2])
        if chosen and chosen[0] != first:
            raise ValueError("Recorded drought ending conflicts with verified death times")
        return first
    return chosen[0] if chosen else None


def rule_awards(data, club):
    """Derive additive awards once from verified dates and stable source identities."""
    year = data["year"]
    awards = [{"id": "member-passing:" + record["memberId"], "memberId": record["memberId"],
               "kind": "member_passing", "points": record["age"], "endedOn": record["diedOn"],
               "beneficiary": "next_of_kin"}
              for record in member_passings(club) if competition_year_for_member(record) == year]
    season = drought_season(club, year)
    if season is None:
        return awards, [], None
    first = _day(season["firstDay"])
    events = drought_events(data, first)
    if events is None:
        return awards, ["drought_verified_dates_needed"], None
    choices = {_day(e["diedOn"]): _key(e["name"], e["born"]) for e in season["endings"]}
    previous, threshold, holds = first, season["thresholdDays"], []
    for day, candidates in sorted(events.items()):
        dry_days = whole_days_between(previous, day)
        if dry_days >= threshold:
            closing = drought_closer(candidates, choices.get(day))
            if closing is None:
                holds.append("drought_ending_order:" + day.isoformat())
            elif len(closing[1]) != 1:
                holds.append("drought_ending_owner:" + day.isoformat())
            else:
                member, pick = closing[1][0]
                multiplier = 2 if pick["pick"] in (1, 50) else 1
                awards.append({"id": "drought:" + str(year) + ":" + pick["id"], "memberId": member,
                    "kind": "drought", "points": (dry_days - threshold + 1) * multiplier,
                    "startedAfter": previous.isoformat(), "endedOn": day.isoformat(),
                    "dryDays": dry_days, "thresholdDays": threshold,
                    "multiplier": multiplier, "pickId": pick["id"], "name": pick["name"]})
        previous = day
    return awards, holds, {"thresholdDays": threshold, "since": previous.isoformat()}


def award_points(data):
    """Validate published additive award identities and arithmetic for readers."""
    totals, seen = {}, set()
    records = data.get("ruleAwards", [])
    if not isinstance(records, list) or len(records) > 310:
        raise ValueError("Invalid competition rule awards")
    for record in records:
        if (not isinstance(record, dict) or record.get("memberId") not in MEMBERS
                or record.get("kind") not in ("drought", "member_passing")
                or not isinstance(record.get("id"), str) or record["id"] in seen
                or type(record.get("points")) is not int or not 1 <= record["points"] <= 732):
            raise ValueError("Invalid or duplicate competition rule award")
        member = record["memberId"]
        ended = _day(record.get("endedOn"))
        if record["kind"] == "member_passing":
            if (record["id"] != "member-passing:" + member or record.get("beneficiary") != "next_of_kin"
                    or not 18 <= record["points"] <= 130):
                raise ValueError("Invalid member passing award")
        else:
            pick_id = record.get("pickId")
            if not isinstance(pick_id, str) or record["id"] != f"drought:{data['year']}:{pick_id}":
                raise ValueError("Invalid drought award identity")
            match = next((p for m in data["members"] if m["id"] == member
                          for p in m["picks"] if p["id"] == pick_id), None)
            threshold = record.get("thresholdDays")
            dry_days = whole_days_between(_day(record.get("startedAfter")), ended)
            if (not match or match["name"] != record.get("name") or type(match["pick"]) is not int
                    or type(threshold) is not int or not 1 <= threshold <= dry_days
                    or record.get("dryDays") != dry_days):
                raise ValueError("Drought award does not match its selection and dates")
            multiplier = 2 if match["pick"] in (1, 50) else 1
            if record.get("multiplier") != multiplier or record["points"] != (dry_days - threshold + 1) * multiplier:
                raise ValueError("Drought award does not match its multiplier")
        seen.add(record["id"])
        totals[member] = totals.get(member, 0) + record["points"]
    return totals


def apply_awarded_points(data,club):
    """GitHub overrides points only; original confirmed death evidence is untouched."""
    entries=validated_corrections(club)
    out=copy.deepcopy(data)
    year=out["year"]
    touched=set()
    members={m["id"]:m for m in out["members"]}
    for c in entries:
        if c["seasonYear"]!=year:
            continue
        member=members.get(c["memberId"])
        if member is None:
            raise ValueError("GitHub correction member not in published season")
        matches=[p for p in member["picks"] if p["id"]==c["pickId"]]
        if len(matches)!=1:
            raise ValueError("GitHub correction selection not in published season")
        pick=matches[0]
        if not pick.get("counted") or _key(pick["name"],pick["born"])!=_key(c["name"],c["born"]):
            raise ValueError("GitHub correction source identity changed or award unrecorded")
        pick["points"]=c["points"]
        touched.add(c["memberId"])
    awards, unresolved, progress = rule_awards(out, club)
    if progress is None:
        out.pop("droughtProgress", None)
    else:
        out["droughtProgress"] = progress
    if awards or unresolved or "ruleAwards" in out or "ruleAwardHolds" in out:
        touched.update(members)
        out.pop("ruleAwards", None)
        out.pop("ruleAwardHolds", None)
        if awards:
            out["ruleAwards"] = awards
        if unresolved:
            out["ruleAwardHolds"] = unresolved
    additive = award_points(out)
    for member in out["members"]:
        if member["id"] in touched:
            member["score"]=sum(p["points"] for p in member["picks"] if p["counted"])+additive.get(member["id"],0)
    return out

def preserve_recorded_rule_awards(existing, proposed):
    """Keep only affected older adjustments in custody when chronology changes."""
    previous = existing.get("ruleAwards", [])
    current = {award["id"]: award for award in proposed.get("ruleAwards", [])}
    differences = [award for award in previous if current.get(award["id"]) != award]
    if not differences:
        return proposed
    # No late verification can silently undo an already published award or
    # award the same part of the older drought to another selection.
    holds = set(proposed.get("ruleAwardHolds", []))
    for award in differences:
        if award["kind"] == "drought":
            start, end = award["startedAfter"], award["endedOn"]
            current = {key: candidate for key, candidate in current.items()
                       if candidate["kind"] != "drought" or not (
                           candidate["startedAfter"] < end and candidate["endedOn"] > start)}
        current[award["id"]] = award
        holds.add("prior_rule_award_needs_correction:" + award["endedOn"])
    result = copy.deepcopy(proposed)
    result["ruleAwards"] = sorted(current.values(), key=lambda award: (award["endedOn"], award["id"]))
    result["ruleAwardHolds"] = sorted(holds)
    additive = award_points(result)
    for member in result["members"]:
        member["score"] = sum(p["points"] for p in member["picks"] if p["counted"]) + additive.get(member["id"], 0)
    return result
