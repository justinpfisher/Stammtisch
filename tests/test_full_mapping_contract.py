"""Mapping contract, reconstructed from the already-public verified register.

The private Google Sheet must never be committed as a fixture. These tests
reconstruct the documented eight-tab cell layout from the published public
register, and exercise the real Google API mapper plus the XLSX importer.
"""
import copy
import datetime as dt
import importlib.util
import json
import pathlib
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("celebration_sync_contract", ROOT / "scripts/sync-celebration-sheet.py")
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)
PUBLIC = json.loads((ROOT / "data/celebration.json").read_text(encoding="utf-8"))
CONFIRMATIONS = json.loads((ROOT / "data/celebration-confirmations.json").read_text(encoding="utf-8"))
observer = sync.load_module("qualify-col-prospective.py", "prospective_source_qualification")
REF = dt.date(1899, 12, 30)


def serial(value):
    return (dt.date.fromisoformat(value) - REF).days if value else None


def cell(value=None, formula=None):
    return {"value": value, "formula": formula}


def sheet_score(member):
    return sum(pick["points"] for pick in member["picks"] if pick["counted"])


def public_as_sheet_cells():
    """Create a complete and repeatable 301-entry sheet mapping fixture."""
    board = {"A1": cell(PUBLIC["year"])}
    sheets = {"LEADERBOARD": board, "buttons": {}}
    for i, member in enumerate(PUBLIC["members"]):
        source = {
            "A1": cell(serial(PUBLIC["asOf"])),
            "B1": cell(member["name"]),
            "E1": cell(sheet_score(member), "SUM(" + ",".join(
                "E" + str(p["sourceRow"]) for p in member["picks"] if p["counted"]
            ) + ")"),
        }
        for pick in member["picks"]:
            row = pick["sourceRow"]
            source[f"A{row}"] = cell(pick["pick"])
            source[f"B{row}"] = cell(pick["sourceName"])
            source[f"C{row}"] = cell(serial(pick["born"]))
            source[f"D{row}"] = cell(
                serial(pick["dateOfPassing"]) if pick["dateOfPassing"] else pick["ageText"]
            )
            source[f"E{row}"] = cell(pick["points"], pick["pointsFormula"])
            if isinstance(pick["pick"], int):
                board[f"{'BCDEFG'[i]}{pick['pick']+2}"] = cell(pick["sourceName"])
        board[f"{'BCDEFG'[i]}2"] = cell(sheet_score(member), f"{member['id']}!E1")
        sheets[member["id"]] = source
    for row, distinction in enumerate(PUBLIC["distinctions"], 2):
        sheets["buttons"][f"A{row}"] = cell(distinction["name"])
        sheets["buttons"][f"B{row}"] = cell(distinction["reason"])
        sheets["buttons"][f"C{row}"] = cell(distinction["imageIdea"])
    return sheets


def to_api(sheets):
    """Google's grid shape with effective values and entered formula cells."""
    result = {"spreadsheetId": sync.EXPECTED_SHEET_ID, "sheets": []}
    for sheet_id, (title, cells) in enumerate(sheets.items(), 10):
        rows = {}
        for address, record in cells.items():
            match = __import__("re").fullmatch(r"([A-Z]+)(\d+)", address)
            if not match:
                raise AssertionError(address)
            col = 0
            for letter in match.group(1):
                col = col * 26 + ord(letter) - 64
            col -= 1
            row = int(match.group(2)) - 1
            while len(rows.setdefault(row, [])) <= col:
                rows[row].append({})
            data = {}
            value = record["value"]
            if value is not None:
                kind = "stringValue" if isinstance(value, str) else "numberValue"
                data["effectiveValue"] = {kind: value}
                if not record["formula"]:
                    data["userEnteredValue"] = {kind: value}
            if record["formula"]:
                data["userEnteredValue"] = {"formulaValue": "=" + record["formula"]}
            rows[row][col] = data
        n = max(rows) + 1
        grid_rows = [{"values": rows.get(row, [])} for row in range(n)]
        result["sheets"].append({
            "properties": {"sheetId": sheet_id, "title": title},
            "data": [{"startRow": 0, "rowData": grid_rows}],
        })
    return result


class FullMappingContractTests(unittest.TestCase):
    def test_all_public_tabs_members_scores_dates_buttons_roundtrip(self):
        mapped = sync.sheets_api_cells(to_api(public_as_sheet_cells()))
        result = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=mapped)
        self.assertEqual(result["asOf"], PUBLIC["asOf"])
        self.assertEqual(result["year"], PUBLIC["year"])
        self.assertEqual(set(mapped), {"LEADERBOARD", "buttons", *sync.importer.MEMBERS})
        self.assertEqual([x["name"] for x in result["distinctions"]],
                         [x["name"] for x in PUBLIC["distinctions"]])
        self.assertEqual(len(result["members"]), 6)
        self.assertEqual(sum(len(m["picks"]) for m in result["members"]), 301)
        for expected, actual in zip(PUBLIC["members"], result["members"]):
            self.assertEqual((actual["id"], actual["score"], actual["name"]),
                             (expected["id"], sheet_score(expected), expected["name"]))
            self.assertEqual(len([p for p in actual["picks"] if isinstance(p["pick"], int)]), 50)
            self.assertEqual(len(set(p["pick"] for p in actual["picks"] if isinstance(p["pick"], int))), 50)
            for old, pick in zip(expected["picks"], actual["picks"]):
                for key in ("id", "pick", "name", "born", "dateOfPassing",
                            "points", "counted", "sourceRow"):
                    self.assertEqual(pick[key], old[key], f"{expected['id']} {pick['id']} {key}")
            self.assertEqual(actual["score"],
                             sum(p["points"] for p in actual["picks"] if p["counted"]))

    def test_observer_checks_sheet_points_separately_from_the_published_bonus(self):
        cells = sync.sheets_api_cells(to_api(public_as_sheet_cells()))
        imported = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=cells)
        candidate = copy.deepcopy(imported)
        member = candidate["members"][0]
        candidate["ruleAwards"] = [{
            "id": f"member-passing:{member['id']}", "kind": "member_passing",
            "memberId": member["id"], "beneficiary": "next_of_kin",
            "endedOn": "2026-12-18", "points": 24,
        }]
        member["score"] += 24
        self.assertNotEqual(observer.allocations(candidate), observer.allocations(imported))
        for published in (PUBLIC, candidate):
            with self.subTest(has_bonus=bool(published.get("ruleAwards"))):
                baseline = observer.source_baseline(published, CONFIRMATIONS, sync)
                self.assertEqual(observer.allocations(imported), observer.allocations(baseline))
                changed = copy.deepcopy(imported)
                pick = next(p for p in changed["members"][0]["picks"] if p["counted"])
                pick["points"] += 1
                changed["members"][0]["score"] += 1
                self.assertNotEqual(observer.allocations(changed), observer.allocations(baseline))

    def test_duplicate_position_fails_closed_even_with_fifty_rows(self):
        sheets = public_as_sheet_cells()
        sheets["jerome"]["A4"]["value"] = sheets["jerome"]["A3"]["value"]
        with self.assertRaisesRegex(ValueError, "position from 1 to 50 exactly once"):
            sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=sheets)

    def test_missing_counted_selection_reference_fails_closed(self):
        sheets = public_as_sheet_cells()
        score_formula = sheets["jerome"]["E1"]["formula"]
        sheets["jerome"]["E1"]["formula"] = score_formula[:-1] + ",E999)"
        with self.assertRaisesRegex(ValueError, "missing selection row"):
            sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=sheets)

    def test_repeated_counted_reference_fails_closed(self):
        sheets = public_as_sheet_cells()
        counted = next(p for p in PUBLIC["members"][2]["picks"] if p["counted"])
        score_formula = sheets["jerome"]["E1"]["formula"]
        sheets["jerome"]["E1"]["formula"] = score_formula[:-1] + f",E{counted['sourceRow']})"
        with self.assertRaisesRegex(ValueError, "repeats a source row"):
            sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=sheets)

    def test_existing_confirmed_date_backfills_undated_scored_source_row(self):
        # Historically, the source scored Dolly Parton before entering a date
        # in its D column. The reviewed confirmation supplies the verified date.
        # Do not re-award the 20 points or reject this legitimate old workbook.
        sheets = public_as_sheet_cells()
        dolly = next(p for p in PUBLIC["members"][-1]["picks"] if p["name"] == "Dolly Parton")
        sheets["jamie"][f"D{dolly['sourceRow']}"]["value"] = None
        imported = sync.importer.import_data(
            None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=sheets
        )
        jamie = next(m for m in imported["members"] if m["id"] == "jamie")
        pick = next(p for p in jamie["picks"] if p["name"] == "Dolly Parton")
        self.assertTrue(pick["counted"])
        self.assertEqual(pick["dateOfPassing"], "2026-08-25")
        self.assertEqual(pick["points"], 20)
        self.assertEqual(jamie["score"], sheet_score(PUBLIC["members"][-1]))

        without_confirmation = [
            c for c in CONFIRMATIONS if not (
                c["memberId"] == "jamie" and c["name"] == "Dolly Parton"
            )
        ]
        with self.assertRaisesRegex(ValueError, "counted passing lacks"):
            sync.importer.import_data(
                None, PUBLIC["capturedAt"], without_confirmation, sheets=sheets
            )

    def test_pasted_text_death_date_cannot_disappear_from_import(self):
        sheets = public_as_sheet_cells()
        eva = next(p for p in PUBLIC["members"][2]["picks"] if p["name"] == "Eva Marie Saint")
        sheets["jerome"][f"D{eva['sourceRow']}"]["value"] = "2026-10-06"
        with self.assertRaisesRegex(ValueError, "unparsed text"):
            sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS, sheets=sheets)

    def test_removing_previously_published_passing_requires_review(self):
        sheets = public_as_sheet_cells()
        eva = next(p for p in PUBLIC["members"][2]["picks"] if p["name"] == "Eva Marie Saint")
        sheets["jerome"][f"D{eva['sourceRow']}"]["value"] = None
        sheets["jerome"]["E1"]["formula"] = "SUM(" + ",".join(
            "E" + str(p["sourceRow"]) for p in PUBLIC["members"][2]["picks"]
            if p["counted"] and p["id"] != eva["id"]
        ) + ")"
        sheets["jerome"]["E1"]["value"] = sheet_score(PUBLIC["members"][2]) - eva["points"]
        sheets["LEADERBOARD"]["D2"]["value"] = sheets["jerome"]["E1"]["value"]
        with self.assertRaisesRegex(ValueError, "Previously published club passing"):
            sync.prepare(to_api(sheets), PUBLIC, CONFIRMATIONS, PUBLIC["capturedAt"],
                         allow_research=False)

    def test_verified_death_penalty_must_match_rules_even_if_totals_match(self):
        sheets = public_as_sheet_cells()
        eva = next(p for p in PUBLIC["members"][2]["picks"] if p["name"] == "Eva Marie Saint")
        sheets["jerome"][f"E{eva['sourceRow']}"]["value"] = 2
        # Deliberately corrupt both the member total and leaderboard together.
        # A basic "totals reconcile" check would otherwise accept the typo.
        sheets["jerome"]["E1"]["value"] = sheet_score(PUBLIC["members"][2]) + 4
        sheets["LEADERBOARD"]["D2"]["value"] = sheets["jerome"]["E1"]["value"]
        with self.assertRaisesRegex(ValueError, "Verified passing points disagree"):
            sync.prepare(to_api(sheets), PUBLIC, CONFIRMATIONS, PUBLIC["capturedAt"],
                         allow_research=False)

    def test_shared_celebrity_cannot_have_two_group_discovery_dates(self):
        sheets = public_as_sheet_cells()
        ken = next(m for m in PUBLIC["members"] if m["id"] == "ken")
        birthday = next(p for p in ken["picks"] if p["name"] == "Kevin Keegan")
        sheets["ken"][f"D{birthday['sourceRow']}"]["value"] = serial("2026-07-21")
        with self.assertRaisesRegex(ValueError, "conflicting group discovery dates"):
            sync.prepare(to_api(sheets), PUBLIC, CONFIRMATIONS, PUBLIC["capturedAt"],
                         allow_research=False)

    def test_actual_death_cannot_be_later_than_club_record(self):
        sheets = public_as_sheet_cells()
        eva = next(p for p in PUBLIC["members"][2]["picks"] if p["name"] == "Eva Marie Saint")
        sheets["jerome"][f"D{eva['sourceRow']}"]["value"] = serial("2026-10-05")
        with self.assertRaisesRegex(ValueError, "discovery date precedes"):
            sync.prepare(to_api(sheets), PUBLIC, CONFIRMATIONS, PUBLIC["capturedAt"],
                         allow_research=False)

    def test_january_snapshot_does_not_republish_unchanged_prior_year(self):
        # The picks can remain active pending the January draft, while 2026
        # calendar-year scoring has ended. Pure as-of/ageing changes stay quiet.
        source = public_as_sheet_cells()
        baseline = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS,
                                              sheets=source)
        future = copy.deepcopy(source)
        for member_id in sync.importer.MEMBERS:
            future[member_id]["A1"]["value"] = serial("2027-01-03")
        with mock.patch.object(sync, "datetime") as clock:
            clock.now.return_value = dt.datetime(2027, 1, 3, 12, tzinfo=dt.timezone.utc)
            result, candidate, additions = sync.prepare(
                to_api(future), baseline, CONFIRMATIONS, "2027-01-03T12:00:00Z",
                allow_research=False
            )
        self.assertEqual(result, {
            "status": "ready", "pending": 0, "publish": False,
            "confirmationsAdded": 0
        })
        self.assertIsNone(candidate)
        self.assertIsNone(additions)

    def test_january_snapshot_holds_changed_material_without_research(self):
        source = public_as_sheet_cells()
        baseline = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS,
                                              sheets=source)
        future = copy.deepcopy(source)
        for member_id in sync.importer.MEMBERS:
            future[member_id]["A1"]["value"] = serial("2027-01-03")
        # Even an apparently harmless public change cannot quietly become
        # part of finalized 2026 records during an unresolved scoring gap.
        future["buttons"]["B2"]["value"] = "Fictional changed award description"
        with mock.patch.object(sync, "datetime") as clock:
            clock.now.return_value = dt.datetime(2027, 1, 3, 12, tzinfo=dt.timezone.utc)
            with self.assertRaisesRegex(ValueError, "Post-year scoring boundary"):
                sync.prepare(to_api(future), baseline, CONFIRMATIONS,
                             "2027-01-03T12:00:00Z", allow_research=False)
        self.assertEqual(
            sync.failure_code(ValueError("Post-year scoring boundary requires qualified transition")),
            "season_boundary_review"
        )

    def test_january_open_season_allows_only_new_passing_rows_through_existing_sheet(self):
        baseline = copy.deepcopy(PUBLIC)
        proposed = copy.deepcopy(PUBLIC)
        proposed["asOf"] = "2027-01-15"
        proposed["capturedAt"] = "2027-01-15T23:00:00Z"
        member = proposed["members"][0]
        pick = member["picks"][0]
        pick.update({"dateOfPassing":"2027-01-15", "actualDeathDate":"2027-01-15",
                     "actualDeathSource":{"sourceUrl":"https://example.test/obituary",
                                           "sourceLabel":"Independent report",
                                           "verifiedOn":"2027-01-16"},
                     "points":1, "counted":True})
        member["score"] += 1
        self.assertTrue(sync.postyear_changes_only_new_deaths(baseline, proposed,
                      {"schemaVersion":1,"corrections":[]}))

        proposed["distinctions"][0]["reason"] = "Unrelated January edit"
        self.assertFalse(sync.postyear_changes_only_new_deaths(baseline, proposed,
                       {"schemaVersion":1,"corrections":[]}))

    def test_new_passing_researches_when_prior_record_has_only_one_source(self):
        sheets = public_as_sheet_cells()
        member = PUBLIC["members"][0]
        pick = member["picks"][0]
        source = sheets[member["id"]]
        died_on = (dt.date.fromisoformat(PUBLIC["asOf"]) + dt.timedelta(days=1)).isoformat()
        verified_on = (dt.date.fromisoformat(died_on) + dt.timedelta(days=1)).isoformat()
        born = dt.date.fromisoformat(pick["born"])
        died = dt.date.fromisoformat(died_on)
        age = died.year - born.year - ((died.month, died.day) < (born.month, born.day))
        points = (10 if age == 100 else 100 - age) * (2 if pick["pick"] in (1, 50) else 1)
        source["A1"]["value"] = serial(died_on)
        source[f"D{pick['sourceRow']}"]["value"] = serial(died_on)
        source[f"E{pick['sourceRow']}"]["value"] = points
        formula = source["E1"]["formula"].rstrip(")")
        source["E1"]["formula"] = formula + f",E{pick['sourceRow']})"
        source["E1"]["value"] = sheet_score(member) + points
        sheets["LEADERBOARD"][f"{'BCDEFG'[0]}2"]["value"] = sheet_score(member) + points
        for other in sync.importer.MEMBERS:
            sheets[other]["A1"]["value"] = serial(died_on)
        evidence = {"actualDeathDate":died_on, "sourceUrl":"https://example.test/obituary",
                    "sourceLabel":"Two independently checked reports", "verifiedOn":verified_on,
                    "evidenceUrls":["https://example.test/obituary", "https://news.example.test/obituary"]}
        one_source = {"memberId":member["id"], "name":pick["name"], "born":pick["born"],
                      "actualDeathDate":died_on, "sourceUrl":"https://example.test/obituary",
                      "sourceLabel":"One report", "verifiedOn":verified_on}
        with mock.patch.object(sync.verifier, "research", return_value=evidence) as research, \
             mock.patch.object(sync, "datetime") as clock:
            clock.now.return_value = dt.datetime.combine(
                dt.date.fromisoformat(verified_on), dt.time(12, tzinfo=dt.timezone.utc)
            )
            result, candidate, combined = sync.prepare(
                to_api(sheets), PUBLIC, CONFIRMATIONS + [one_source],
                verified_on + "T12:00:00Z", allow_research=True
            )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["confirmationsAdded"], 1)
        self.assertEqual(combined[-1]["evidenceUrls"], evidence["evidenceUrls"])
        self.assertIsNotNone(candidate)
        research.assert_called_once()

    def test_new_draft_fails_as_season_transition_before_old_confirmations(self):
        # A newly drafted member's list need not retain a person whose death
        # was confirmed during 2026. Such changes must report the transition,
        # not a false corruption of the preserved prior-season evidence.
        source = public_as_sheet_cells()
        baseline = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS,
                                              sheets=source)
        future = copy.deepcopy(source)
        future["LEADERBOARD"]["A1"]["value"] = 2027
        for member_id in sync.importer.MEMBERS:
            future[member_id]["A1"]["value"] = serial("2027-01-03")
        old = next(p for p in PUBLIC["members"][-1]["picks"] if p["name"] == "Dolly Parton")
        self.assertEqual(old["pick"], 18)
        future["jamie"][f"B{old['sourceRow']}"]["value"] = "Fictional Draft Replacement"
        future["LEADERBOARD"][f"G{old['pick'] + 2}"]["value"] = "Fictional Draft Replacement"
        with mock.patch.object(sync, "datetime") as clock:
            clock.now.return_value = dt.datetime(2027, 1, 3, 12, tzinfo=dt.timezone.utc)
            with self.assertRaisesRegex(ValueError, "New pool season requires review"):
                sync.prepare(to_api(future), baseline, CONFIRMATIONS,
                             "2027-01-03T12:00:00Z", allow_research=False)

    def test_unqualified_2027_source_season_remains_blocked(self):
        source = public_as_sheet_cells()
        baseline = sync.importer.import_data(None, PUBLIC["capturedAt"], CONFIRMATIONS,
                                              sheets=source)
        future = copy.deepcopy(source)
        future["LEADERBOARD"]["A1"]["value"] = 2027
        for member_id in sync.importer.MEMBERS:
            future[member_id]["A1"]["value"] = serial("2027-01-03")
        with mock.patch.object(sync, "datetime") as clock:
            clock.now.return_value = dt.datetime(2027, 1, 3, 12, tzinfo=dt.timezone.utc)
            with self.assertRaisesRegex(ValueError, "New pool season requires review"):
                sync.prepare(to_api(future), baseline, CONFIRMATIONS,
                             "2027-01-03T12:00:00Z", allow_research=False)

    def test_exact_named_tab_cannot_silently_become_other_member(self):
        sheets = public_as_sheet_cells()
        sheets["matt"]["B1"]["value"] = "Jerome"
        with self.assertRaisesRegex(ValueError, "verified club identity"):
            sync.sheets_api_cells(to_api(sheets))


if __name__ == "__main__":
    unittest.main()
