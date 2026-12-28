"""Prepare a verified, atomic Celebration website data refresh from Google Sheets API.

Read-only toward Google. The script writes only two allowlisted public-site data
files, and only after all input/research checks succeed. It never commits or
deploys; the workflow is responsible for tests, git, Pages and state promotion.
"""
import argparse
import copy
import hmac
import importlib.util
import json
import os
import pathlib
import re
import sys
from datetime import date, datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXPECTED_SHEET_ID = "1B8tZFjIa5FsyBaex42Atg7pJ5Y86Lj1vHeJMRhrqrCY"

def load_module(filename, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

importer = load_module("import-celebration.py", "celebration_importer")
verifier = load_module("verify-celebration-death.py", "celebration_verifier")
authority = load_module("col-github-authority.py", "celebration_git_authority")

def column_name(index):
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters

# These are the established six public member identities. B1 is an independent
# check when a tab has been renamed; the tab title alone must not determine who
# receives a score. Never infer a seventh member or a new season automatically.
MEMBER_LABELS = {
    "matt": "Matt", "fish": "Justin", "jerome": "Jerome",
    "ken": "Ken", "marc": "Marc", "jamie": "Jamie",
}
KNOWN_BUTTONS = {
    "rainmaker", "droughtmaker", "cavalcade of calamity",
    "copycat", "hand of providence", "summit in purgatory",
}
# Google Sheets may quote/escape tab titles and may use absolute cell references.
MEMBER_SCORE_REF = re.compile(
    r"(?P<sheet>'(?:[^']|'')+'|[A-Za-z_][\w]*)!\$?E\$?1\b", re.I
)


def normalized_label(value):
    return " ".join(str(value or "").split()).casefold()


def looks_like_member_tab(cells):
    def value(address):
        return cells.get(address, {}).get("value")
    return (
        isinstance(value("A1"), (int, float))
        and isinstance(value("B1"), str)
        and isinstance(value("E1"), (int, float))
        and bool(cells.get("E1", {}).get("formula"))
        and isinstance(value("B3"), str)
    )


def looks_like_leaderboard(cells):
    return (
        isinstance(cells.get("A1", {}).get("value"), (int, float))
        and all(isinstance(cells.get(f"{col}2", {}).get("value"), (int, float))
                and bool(MEMBER_SCORE_REF.search(cells.get(f"{col}2", {}).get("formula") or ""))
                for col in "BCDEFG")
    )


def looks_like_buttons(cells):
    names = {
        normalized_label(cell.get("value"))
        for ref, cell in cells.items()
        if re.fullmatch(r"A(?:[2-9]|[1-9]\d+)", ref)
        and isinstance(cell.get("value"), str)
    }
    return len(KNOWN_BUTTONS & names) >= 3


def canonical_sheet_mapping(tabs):
    """Resolve verified identities despite simple renames; reject ambiguity.

    This is **not** a best-effort fuzzy matcher. Required tabs must map uniquely,
    and unfamiliar additional tabs are never discarded from the site import.
    """
    expected = ["LEADERBOARD", "buttons", *importer.MEMBERS]
    mapped, assigned = {}, set()

    # Exact case/whitespace variants are safe for established logical tabs.
    for target in expected:
        choices = [title for title in tabs if normalized_label(title) == normalized_label(target)]
        if len(choices) > 1:
            raise ValueError("Ambiguous tab identity in live workbook")
        if choices:
            mapped[target] = choices[0]
            assigned.add(choices[0])

    for member_id, label in MEMBER_LABELS.items():
        if member_id in mapped:
            continue
        options = [
            title for title, cells in tabs.items()
            if title not in assigned
            and looks_like_member_tab(cells)
            and normalized_label(cells["B1"]["value"]) == normalized_label(label)
        ]
        if len(options) > 1:
            raise ValueError("Ambiguous member tab identity in live workbook")
        if len(options) == 1:
            mapped[member_id] = options[0]
            assigned.add(options[0])

    for role, predicate in (
        ("LEADERBOARD", looks_like_leaderboard),
        ("buttons", looks_like_buttons),
    ):
        if role in mapped:
            continue
        options = [
            title for title, cells in tabs.items()
            if title not in assigned and predicate(cells)
        ]
        if len(options) > 1:
            raise ValueError("Ambiguous supporting tab identity in live workbook")
        if len(options) == 1:
            mapped[role] = options[0]
            assigned.add(options[0])

    missing = set(expected) - set(mapped)
    extra = set(tabs) - assigned
    if missing and extra:
        raise ValueError("Expected tabs missing and additional unmapped tabs present")
    if missing:
        raise ValueError("Expected tabs missing from live workbook")
    if extra:
        raise ValueError("Additional unmapped tabs present in live workbook")
    # An exact tab name is not sufficient authority to assign its contents to a
    # member. A worksheet accidentally swapped or repurposed under the same
    # title must not silently reassign people or scores.
    for member_id, expected_label in MEMBER_LABELS.items():
        member_cells = tabs[mapped[member_id]]
        if (not looks_like_member_tab(member_cells)
                or normalized_label(member_cells["B1"]["value"]) != normalized_label(expected_label)):
            raise ValueError("Member tab content does not match its verified club identity")
    if not looks_like_leaderboard(tabs[mapped["LEADERBOARD"]]):
        raise ValueError("Leaderboard structure changed; manual mapping review required")
    if not looks_like_buttons(tabs[mapped["buttons"]]):
        raise ValueError("Button tab structure changed; manual mapping review required")
    return mapped


def original_sheet_reference(ref):
    if ref.startswith("'") and ref.endswith("'"):
        return ref[1:-1].replace("''", "'")
    return ref


def normalise_board_member_links(board, mapping):
    """Rewrite references solely in the ephemeral import copy, never Google.

    The legacy importer understands canonical names such as 'matt!E1'.
    Resolve Google formulas against the verified actual tab names instead of
    trusting a substring match when tab titles change.
    """
    lookup = {normalized_label(raw_title): member_id
              for member_id, raw_title in mapping.items() if member_id in importer.MEMBERS}
    # Accept canonical aliases where Google preserves old spelling.
    lookup.update({normalized_label(member_id): member_id for member_id in importer.MEMBERS})
    mapped_members = []
    for col in "BCDEFG":
        entry = board.get(f"{col}2")
        formula = entry.get("formula") if entry else None
        hits = list(MEMBER_SCORE_REF.finditer(formula or ""))
        if len(hits) != 1:
            raise ValueError("Cannot resolve leaderboard member formula safely")
        hit = hits[0]
        sheet_label = original_sheet_reference(hit.group("sheet"))
        member_id = lookup.get(normalized_label(sheet_label))
        if member_id is None:
            raise ValueError("Leaderboard references an unmapped member tab")
        mapped_members.append(member_id)
        entry["formula"] = (
            formula[:hit.start()] + f"{member_id}!E1" + formula[hit.end():]
        )
    if set(mapped_members) != set(importer.MEMBERS):
        raise ValueError("Leaderboard does not reference each member exactly once")


def sheets_api_cells(workbook):
    """Convert the live authorised Sheets response into a verified canonical map.

    Never send the private workbook into public logs or GitHub Issues.
    """
    if workbook.get("spreadsheetId") != EXPECTED_SHEET_ID:
        raise ValueError("Unexpected spreadsheet identity")
    tabs = {}
    for sheet in workbook.get("sheets", []):
        title = sheet.get("properties", {}).get("title")
        if not isinstance(title, str) or not title or title in tabs:
            raise ValueError("Missing or duplicate tab")
        cells = {}
        for grid in sheet.get("data", []):
            start_row, start_col = grid.get("startRow", 0), grid.get("startColumn", 0)
            for row_offset, row in enumerate(grid.get("rowData", [])):
                for col_offset, cell in enumerate(row.get("values", [])):
                    effective = cell.get("effectiveValue", cell.get("userEnteredValue", {}))
                    if "errorValue" in effective:
                        raise ValueError("Spreadsheet has a calculated cell error")
                    value = next((effective[k] for k in ("numberValue", "stringValue", "boolValue") if k in effective), None)
                    formula = cell.get("userEnteredValue", {}).get("formulaValue")
                    if value is None and formula is None:
                        continue
                    address = f"{column_name(start_col + col_offset)}{start_row + row_offset + 1}"
                    if address in cells:
                        raise ValueError("Overlapping Sheet data regions")
                    cells[address] = {"value": value, "formula": formula.lstrip("=") if formula else None}
        tabs[title] = cells
    mapping = canonical_sheet_mapping(tabs)
    canonical = {name: copy.deepcopy(tabs[title]) for name, title in mapping.items()}
    # The imported workbook is an input, not the final authority for explicit
    # GitHub-recorded corrections. Leaderboard formula normalization remains
    # limited to the verified tab identities.
    normalise_board_member_links(canonical["LEADERBOARD"], mapping)
    return canonical


def public_material(data):
    """Discard only derived ageing and timestamp noise when deciding to publish."""
    result = copy.deepcopy(data)
    result.pop("capturedAt", None)
    result.pop("asOf", None)
    for member in result["members"]:
        for pick in member["picks"]:
            if not pick["counted"] and not pick["dateOfPassing"]:
                pick.pop("ageText", None)
                # Volatile age-derived formulas can recalculate without an
                # entered edit and do not need a new deployment. But a literal
                # unawarded point value is still referenced by the site's
                # source-difference note. Never silently discard a manual
                # numeric edit to that value.
                if pick.get("pointsFormula"):
                    pick.pop("points", None)
    return result

def verified_evidence(pick, confirmation=None):
    source = pick.get("actualDeathSource") or pick.get("dateSource") or {}
    confirmed_date = pick.get("actualDeathDate") or (pick.get("dateSource") or {}).get("dateOfPassing")
    evidence_urls = source.get("evidenceUrls") or (pick.get("dateSource") or {}).get("evidenceUrls")
    # The importer deliberately keeps the display source compact. Reuse the
    # matching, vetted confirmation record rather than requiring a second lookup.
    if (not evidence_urls and confirmation and
            confirmation.get("actualDeathDate") == confirmed_date and
            confirmation.get("sourceUrl") == source.get("sourceUrl")):
        evidence_urls = confirmation.get("evidenceUrls")
    independent_sources = (isinstance(evidence_urls, list) and
                           len({url for url in evidence_urls if isinstance(url, str) and
                                url.startswith("https://")}) >= 2)
    if (confirmed_date and source.get("sourceUrl", "").startswith("https://")
            and source.get("sourceLabel") and source.get("verifiedOn") and independent_sources):
        return {"actualDeathDate":confirmed_date, "sourceUrl":source["sourceUrl"],
                "sourceLabel":source["sourceLabel"], "verifiedOn":source["verifiedOn"],
                "evidenceUrls":list(evidence_urls),
                **({"deathTiming":pick["deathTiming"]} if pick.get("deathTiming") else {})}
    return None

def newly_reported_deaths(existing, proposed):
    previous = {p["id"]:p for m in existing["members"] for p in m["picks"]}
    for member in proposed["members"]:
        for pick in member["picks"]:
            old = previous.get(pick["id"])
            same_person = old and (old["name"], old["born"]) == (pick["name"], pick["born"])
            now_reported = pick["dateOfPassing"] is not None or pick["counted"]
            # A previously scored but undated record is not proof of death:
            # verify when its first date is added, without rechecking unchanged
            # existing incomplete records on unrelated spreadsheet edits.
            new_identity = not same_person
            newly_dated = same_person and old["dateOfPassing"] is None and pick["dateOfPassing"] is not None
            newly_counted = same_person and not old["counted"] and pick["counted"]
            if now_reported and (new_identity or newly_dated or newly_counted):
                yield member["id"], pick

def postyear_changes_only_new_deaths(existing, proposed, corrections):
    """After the source's calendar-year label advances, allow only verified death rows.

    The competition season remains open through the third-Friday January handover.
    This guard keeps the already adopted Sheet input path while refusing unrelated
    edits to the prior season. The prospective Node calculation checks each event's
    exact competition year and allocation before the workflow can commit it.
    """
    expected = authority.preserve_recorded_rule_awards(existing, authority.apply_awarded_points(existing, corrections))
    corrected = authority.preserve_recorded_rule_awards(existing, authority.apply_awarded_points(proposed, corrections))
    events = list(newly_reported_deaths(existing, proposed))
    if not events:
        return public_material(corrected) == public_material(expected)
    event_keys = {(verifier.norm(pick["name"]), pick["born"]) for _, pick in events}
    prior = {pick["id"]: pick for member in expected["members"] for pick in member["picks"]}
    stripped = copy.deepcopy(corrected)
    for member in stripped["members"]:
        kept = []
        for pick in member["picks"]:
            if (verifier.norm(pick["name"]), pick["born"]) in event_keys:
                previous = prior.get(pick["id"])
                if previous and (verifier.norm(previous["name"]), previous["born"]) == (
                    verifier.norm(pick["name"]), pick["born"]
                ):
                    kept.append(copy.deepcopy(previous))
            else:
                kept.append(pick)
        member["picks"] = kept
        member["score"] = sum(p["points"] for p in kept if p.get("counted"))
    # Restore the corresponding additive award projection after stripping
    # genuinely new events from the candidate for this comparison.
    stripped = authority.preserve_recorded_rule_awards(existing, authority.apply_awarded_points(stripped, corrections))
    return public_material(stripped) == public_material(expected)

def prepare(workbook, existing, confirmations, checked_at, allow_research=True, corrections=None,
            researcher=None, review_secret=None):
    corrections = corrections if corrections is not None else {"schemaVersion": 1, "corrections": []}
    authored = authority.validated_corrections(corrections)
    sheets = sheets_api_cells(workbook)
    # The old season's vetted confirmations are tied to its exact people and
    # selections. Refuse a new competition year BEFORE applying those records
    # to a newly drafted workbook; otherwise its inevitable identity changes
    # surface as a misleading historical-confirmation error.
    if sheets["LEADERBOARD"]["A1"]["value"] != existing["year"]:
        raise ValueError("New pool season requires review of draft and award rules")
    candidate = importer.import_data(None, checked_at, confirmations, sheets=sheets)
    if candidate["year"] != existing["year"]:
        raise ValueError("New pool season requires review of draft and award rules")
    if not candidate["asOf"] or candidate["asOf"] < existing["asOf"]:
        raise ValueError("Spreadsheet snapshot date regressed or is missing")
    if candidate["asOf"] > datetime.now(timezone.utc).date().isoformat():
        # Sheets may use Eastern Time. A future date, however, is never acceptable.
        raise ValueError("Spreadsheet snapshot date is in the future")
    authority.check_frozen_roster(existing, candidate, corrections)
    # Do not silently erase a public club commemoration through a cell
    # deletion, formula error, or mistaken paste. Corrections of established
    # deaths need reviewed action rather than automatic "resurrection".
    previous = {p["id"]: p for m in existing["members"] for p in m["picks"]}
    for member in candidate["members"]:
        for pick in member["picks"]:
            prior = previous.get(pick["id"])
            if (prior and prior["name"] == pick["name"] and prior["born"] == pick["born"]
                    and prior.get("dateOfPassing") and not pick.get("dateOfPassing")):
                raise ValueError("Previously published club passing was removed without review")
    # Previously verified death dates remain authoritative after a later Sheet
    # correction. Otherwise an old group discovery date can be accidentally
    # moved to *before* the independently established death without triggering
    # the "newly reported" gate.
    for member in candidate["members"]:
        for pick in member["picks"]:
            recorded = pick.get("dateOfPassing")
            actual = pick.get("actualDeathDate") or (pick.get("dateSource") or {}).get("dateOfPassing")
            if recorded and actual and recorded < actual:
                raise ValueError("Club discovery date precedes the verified actual death date")
    # The pool recognises one collective group-discovery date per celebrity,
    # even if two members list that person (including Birthday Buffet). Conflicting
    # source dates must not silently choose whichever entry renders first.
    shared = {}
    for member in candidate["members"]:
        for pick in member["picks"]:
            identity = (verifier.norm(pick["name"]), pick["born"])
            shared.setdefault(identity, []).append(pick)
    for entries in shared.values():
        discovered = {p["dateOfPassing"] for p in entries if p.get("dateOfPassing")}
        actual = {p.get("actualDeathDate") or (p.get("dateSource") or {}).get("dateOfPassing")
                  for p in entries}
        actual.discard(None)
        if len(discovered) > 1:
            raise ValueError("Shared celebrity has conflicting group discovery dates")
        if len(actual) > 1:
            raise ValueError("Shared celebrity has conflicting verified death dates")
    # For independently verified actual death dates, check the club's
    # arithmetic even if the Sheet's own totals reconcile. A consistent typo
    # could otherwise change both the leaderboard and the website together.
    # Preserve explicitly approved group-voted allocations (Kevin Keegan).
    for member in candidate["members"]:
        for pick in member["picks"]:
            verified_date = pick.get("actualDeathDate") or (
                pick.get("dateSource") or {}
            ).get("dateOfPassing")
            if not pick["counted"] or not verified_date or pick.get("allocationDecision"):
                continue
            born = date.fromisoformat(pick["born"])
            died = date.fromisoformat(verified_date)
            years = died.year - born.year - ((died.month, died.day) <
                                             (born.month, born.day))
            base = 10 if years == 100 else 100 - years
            expected = base * (2 if pick["pick"] in (1, 50) else 1)
            if pick["points"] != expected and not authority.overridden_pick(
                authored, candidate["year"], member["id"], pick
            ):
                raise ValueError("Verified passing points disagree with the club's scoring rules")
    confirmation_records = {}
    for record in confirmations:
        key = (record["memberId"], record["name"], record["born"])
        confirmation_records.setdefault(key, []).append(record)

    def retained_evidence(member_id, pick):
        direct = verified_evidence(pick)
        if direct:
            return direct
        for record in confirmation_records.get((member_id, pick["name"], pick["born"]), []):
            evidence = verified_evidence(pick, record)
            if evidence:
                return evidence
        return None

    known_sources = {}
    for member in candidate["members"]:
        for pick in member["picks"]:
            evidence = retained_evidence(member["id"], pick)
            if evidence:
                known_sources[(pick["name"], pick["born"])] = evidence
    to_append, missing, researched = [], [], {}
    for member_id, pick in newly_reported_deaths(existing, candidate):
        report = (member_id, pick["id"], pick["name"], pick["born"], pick["dateOfPassing"])
        if not pick["dateOfPassing"]:
            missing.append((*report, "missing_discovery_date", None))
            continue
        identity = (pick["name"], pick["born"])
        evidence = known_sources.get(identity)
        if not evidence and allow_research:
            if identity not in researched:
                researched[identity] = (researcher or verifier.research)(
                    pick["name"], pick["born"], pick["dateOfPassing"])
            evidence = researched[identity]
        if not evidence:
            missing.append((*report, "missing_corroboration", None))
            continue
        if evidence["actualDeathDate"] > pick["dateOfPassing"]:
            missing.append((*report, "discovery_precedes_death", evidence["actualDeathDate"]))
            continue
        if not retained_evidence(member_id, pick):
            to_append.append({"memberId":member_id, "name":pick["name"],
                              "born":pick["born"], **evidence})
            known_sources[identity] = evidence
    if missing:
        status = {"status": "review_required", "pending": len(missing),
                  "publish": False, "confirmationsAdded": 0}
        if review_secret:
            # The public issue can compare the exact hold without exposing identities or dates.
            identity = json.dumps(
                ["col-corroboration-hold-v1", candidate["year"], sorted(missing, key=lambda item: item[:2])],
                separators=(",", ":"),
            )
            status["reviewKey"] = hmac.digest(review_secret.encode(), identity.encode(), "sha256").hex()
        return status, None, None
    combined = confirmations + to_append
    if to_append:
        candidate = importer.import_data(None, checked_at, combined, sheets=sheets)
    # Always reapply committed GitHub corrections, so later routine Sheet
    # imports cannot restore an older point allocation or leaderboard total.
    candidate = authority.preserve_recorded_rule_awards(existing, authority.apply_awarded_points(candidate, corrections))
    # The Sheet's display date can enter January while the adopted scoring
    # season remains open until the third Friday at 8 p.m. Keep that ordinary
    # scoring path, but admit only independently checked death-row changes
    # after the calendar-year label advances. The connected deterministic
    # prospective check enforces the exact event season and calculation.
    if date.fromisoformat(candidate["asOf"]).year > candidate["year"] and not postyear_changes_only_new_deaths(
        existing, candidate, corrections
    ):
        raise ValueError("Post-year scoring boundary requires qualified transition")
    changed = public_material(candidate) != public_material(existing)
    return {"status":"ready", "pending":0, "publish":changed,
            "confirmationsAdded":len(to_append)}, (candidate if changed else None), (combined if to_append else None)

def failure_code(exc):
    """Return a metadata-only diagnostic label; never publish Sheet content."""
    message = str(exc)
    codes = (
        ("Unexpected spreadsheet identity", "spreadsheet_identity"),
        ("Missing or duplicate tab", "tab_identity"),
        ("Spreadsheet has a calculated cell error", "cell_calculation"),
        ("Overlapping Sheet data regions", "overlapping_regions"),
        ("Spreadsheet tab mapping changed", "unsupported_tabs"),
        ("Ambiguous tab identity", "ambiguous_tab_identity"),
        ("Ambiguous member tab identity", "ambiguous_member_identity"),
        ("Ambiguous supporting tab identity", "ambiguous_supporting_tab"),
        ("Cannot resolve leaderboard member formula safely", "leaderboard_formula_unresolved"),
        ("Leaderboard references an unmapped member tab", "leaderboard_unmapped_reference"),
        ("Leaderboard does not reference each member exactly once", "leaderboard_duplicate_reference"),
        ("Expected tabs missing and additional unmapped tabs present", "missing_and_extra_tabs"),
        ("Expected tabs missing from live workbook", "required_tabs_missing"),
        ("Additional unmapped tabs present in live workbook", "extra_tabs_present"),
        ("Sheet names changed", "unsupported_tabs"),
        ("Member tab content does not match its verified club identity", "member_identity_conflict"),
        ("Leaderboard structure changed", "leaderboard_structure_changed"),
        ("Button tab structure changed", "button_tab_structure_changed"),
        ("Club discovery date precedes", "discovery_precedes_death"),
        ("Shared celebrity has conflicting group discovery dates", "shared_group_discovery_conflict"),
        ("Verified passing points disagree", "verified_scoring_conflict"),
        ("Shared celebrity has conflicting verified death dates", "shared_actual_death_conflict"),
        ("Previously published club passing was removed", "published_passing_removed"),
        ("Member snapshot date is missing", "snapshot_date_invalid"),
        ("A passing date was entered as unparsed text", "unparsed_passing_date"),
        ("Selection number or extra entry label is invalid", "invalid_selection_number"),
        ("The numbered selections must contain every position", "duplicate_or_missing_selection"),
        ("A member has duplicate celebrity selections", "duplicate_member_selection"),
        ("Counted score formula references a missing", "missing_counted_selection"),
        ("The member total formula repeats a source row", "duplicate_score_reference"),
        ("Selection birth date is missing", "invalid_birth_date"),
        ("Recorded passing date is outside", "invalid_recorded_death_date"),
        ("A counted passing lacks a valid recorded date", "counted_passing_date_missing"),
        ("Selection points must be numeric", "invalid_points_type"),
        ("A numbered selection name is blank", "blank_selection_name"),
        ("Unrecognized total formula", "unsupported_score_formula"),
        ("Invalid points in", "invalid_point_value"),
        ("Member sheets have inconsistent snapshot dates", "inconsistent_snapshot_dates"),
        ("The imported entries do not reconcile", "member_score_mismatch"),
        ("The number of picks changed", "selection_count_mismatch"),
        ("Cannot match leaderboard column", "leaderboard_column_formula"),
        ("Leaderboard total differs", "leaderboard_score_mismatch"),
        ("Leaderboard/name mismatch", "leaderboard_selection_mismatch"),
        ("A confirmed record no longer matches", "confirmed_record_identity"),
        ("The record conflicts with a verified actual death date", "verified_date_conflict"),
        ("The sheet conflicts with a verified date of passing", "confirmed_sheet_date_conflict"),
        ("Post-year scoring boundary requires qualified transition", "season_boundary_review"),
        ("New pool season requires review", "season_review"),
        ("Annual redraft ended", "roster_frozen_after_member_passing"),
        ("Spreadsheet snapshot date regressed or is missing", "snapshot_date_regressed"),
        ("Spreadsheet snapshot date is in the future", "future_snapshot_date"),
    )
    for prefix, code in codes:
        if message.startswith(prefix):
            return code
    return "unclassified_validation_error" if isinstance(exc, ValueError) else "internal_processing_error"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", type=pathlib.Path, required=True)
    parser.add_argument("--existing", type=pathlib.Path, default=ROOT / "data/celebration.json")
    parser.add_argument("--confirmations", type=pathlib.Path, default=ROOT / "data/celebration-confirmations.json")
    parser.add_argument("--club-state", type=pathlib.Path,
                        default=ROOT / "data/col-club-state.json")
    parser.add_argument("--status", type=pathlib.Path, required=True)
    parser.add_argument("--checked-at", required=True)
    parser.add_argument("--disable-research", action="store_true")
    parser.add_argument("--web-research-state", type=pathlib.Path)
    args = parser.parse_args()
    workbook = json.loads(args.workbook.read_text(encoding="utf-8"))
    existing = json.loads(args.existing.read_text(encoding="utf-8"))
    confirmations = json.loads(args.confirmations.read_text(encoding="utf-8"))
    corrections = json.loads(args.club_state.read_text(encoding="utf-8"))
    datetime.fromisoformat(args.checked_at.replace("Z", "+00:00"))
    researcher = None
    if args.web_research_state and args.web_research_state.is_file():
        # Cached, already checked public sources are reusable; never call the
        # paid provider here. A missing/unreadable cache keeps the free path.
        try:
            web = load_module("research-col-death-web.py", "col_web_evidence")
            state = web.read_state(args.web_research_state, os.environ["MONITOR_STATE_KEY"])
            researcher = lambda name, born, known: (
                web.cached_evidence(state, name, born, known) or verifier.research(name, born, known))
        except Exception:
            researcher = None
    try:
        result, data, combined = prepare(workbook, existing, confirmations, args.checked_at,
                                         allow_research=not args.disable_research,
                                         corrections=corrections, researcher=researcher,
                                         review_secret=os.environ.get("MONITOR_STATE_KEY"))
    except Exception as exc:
        # No private names, values, formulas, dates, or source snippets in public
        # GitHub logs/issues. The failure label is a fixed, allowlisted code.
        args.status.parent.mkdir(parents=True, exist_ok=True)
        args.status.write_text(json.dumps({"status": "failed", "errorCode": failure_code(exc)}),
                               encoding="utf-8")
        raise
    args.status.parent.mkdir(parents=True, exist_ok=True)
    args.status.write_text(json.dumps(result), encoding="utf-8")
    if result["status"] != "ready":
        raise ValueError("One or more newly reported deaths require independent verification")
    if data is not None:
        args.existing.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if combined is not None:
        args.confirmations.write_text(json.dumps(combined, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Site data " + ("prepared" if data else "already current") +
          f"; corroborated new records: {result['confirmationsAdded']}")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Celebration site sync stopped safely: " + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
