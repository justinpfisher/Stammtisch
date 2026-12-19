import copy
import datetime as dt
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).parents[1]
def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

authority = load("col_authority", "col-github-authority.py")
sync = load("col_sync_authority", "sync-celebration-sheet.py")

def awarded():
    pick = {"id":"matt-3","pick":1,"name":"Sample Person","born":"1928-10-05",
            "dateOfPassing":"2026-10-06", "actualDeathDate":"2026-10-05",
            "actualDeathSource":{"sourceUrl":"https://example.com/independent",
                                 "sourceLabel":"Reviewed record","verifiedOn":"2026-10-07"},
            "counted":True,"points":4}
    return {"year":2026,"asOf":"2026-10-07","capturedAt":"2026-10-07T22:00:00Z",
            "members":[{"id":"matt","name":"Matt","score":4,"picks":[pick]}],
            "distinctions":[]}

def ledger(points=7):
    return {"schemaVersion":1,"pointsCorrections":[{
        "seasonYear":2026,"memberId":"matt","pickId":"matt-3",
        "name":"Sample Person","born":"1928-10-05","points":points
    }]}


def rule_fixture():
    data = awarded()
    data["asOf"] = "2026-05-15"
    shining = data["members"][0]["picks"][0]
    shining.update(name="Fictional Diamond", dateOfPassing="2026-05-15",
                   actualDeathDate="2026-05-15", points=4)
    earlier = dict(shining, id="matt-4", pick=2, name="Fictional earlier passing",
                   dateOfPassing="2026-05-04", actualDeathDate="2026-05-04", points=-1)
    data["members"][0]["picks"].append(earlier)
    data["members"][0]["score"] = 3
    club = {"schemaVersion":1,"pointsCorrections":[],
            "droughtSeasons":[{"seasonYear":2026,"firstDay":"2026-05-01",
                               "thresholdDays":10,"endings":[]}]}
    return data, club


class RuleAddendaTests(unittest.TestCase):
    def test_previous_competition_reconciles_completed_and_open_intervals(self):
        dates = ["2025-06-11", "2025-07-22", "2025-08-17"]
        self.assertEqual(authority.longest_prior_drought("2025-06-01","2026-01-16",dates,False),40)
        self.assertEqual(authority.longest_prior_drought("2025-06-01","2026-01-16",dates,True),151)

    def test_diamond_doubles_only_the_drought_bonus_and_recalculation_is_idempotent(self):
        base, club = rule_fixture()
        output = authority.apply_awarded_points(base, club)
        award, = output["ruleAwards"]
        self.assertEqual((award["dryDays"],award["points"],award["multiplier"]), (10,2,2))
        self.assertEqual(output["members"][0]["picks"],base["members"][0]["picks"])
        self.assertEqual(output["members"][0]["score"],5)
        self.assertEqual(authority.apply_awarded_points(output,club),output)
        self.assertEqual(list(sync.newly_reported_deaths(base,output)),[])

    def test_same_day_ending_can_be_held_without_stopping_existing_scores(self):
        base, club = rule_fixture()
        picks = base["members"][0]["picks"]
        picks.append(dict(picks[0],id="matt-5",pick=3,name="Another fictional passing",points=1))
        base["members"][0]["score"] += 1
        held = authority.apply_awarded_points(base,club)
        self.assertEqual(held["members"][0]["score"],4)
        self.assertEqual(held["ruleAwardHolds"],["drought_ending_order:2026-05-15"])
        self.assertNotIn("ruleAwards",held)
        club["droughtSeasons"][0]["endings"]=[{"diedOn":"2026-05-15",
            "name":"Another fictional passing","born":picks[0]["born"]}]
        decided = authority.apply_awarded_points(base,club)
        self.assertEqual(decided["ruleAwards"][0]["points"],1)
        self.assertEqual(decided["ruleAwards"][0]["pickId"],"matt-5")


    def test_chronology_ignores_provably_pre_season_unverified_rows_only(self):
        base, club = rule_fixture()
        base["members"][0]["picks"].append({
            "id":"matt-7","pick":3,"name":"Fictional archive passing","born":"1930-01-01",
            "dateOfPassing":"2026-04-29","counted":True,"points":4
        })
        base["members"][0]["score"] += 4
        self.assertEqual(len(authority.apply_awarded_points(base,club)["ruleAwards"]),1)
        base["members"][0]["picks"][-1]["dateOfPassing"] = "2026-05-03"
        blocked = authority.apply_awarded_points(base,club)
        self.assertEqual(blocked["ruleAwardHolds"],["drought_verified_dates_needed"])
        self.assertNotIn("droughtProgress",blocked)

    def test_open_drought_preserves_standings_and_records_the_growing_bounty(self):
        base, club = rule_fixture()
        picks = base["members"][0]["picks"]
        base["members"][0]["picks"] = picks[1:]
        base["members"][0]["score"] = -1
        projected = authority.apply_awarded_points(base,club)
        self.assertEqual(projected["members"][0]["score"],-1)
        self.assertNotIn("ruleAwards",projected)
        self.assertEqual(projected["droughtProgress"],{"since":"2026-05-04","thresholdDays":10})

    def test_undeclared_second_numbered_owner_prevents_unilateral_historical_bonus(self):
        base, club = rule_fixture()
        shared = dict(base["members"][0]["picks"][0],id="marc-3",pick=4,counted=False,
                      dateOfPassing=None,actualDeathDate=None,points=0)
        base["members"].append({"id":"marc","score":0,"picks":[shared]})
        held = authority.apply_awarded_points(base,club)
        self.assertEqual(held["ruleAwardHolds"],["drought_ending_owner:2026-05-15"])
        self.assertNotIn("ruleAwards",held)


    def test_a_late_conflict_preserves_prior_award_and_unrelated_scores(self):
        base, club = rule_fixture()
        old = authority.apply_awarded_points(base,club)
        old_award, = old["ruleAwards"]
        for member in base["members"]:
            if member["id"]=="matt":
                member["picks"].append(dict(member["picks"][0],id="matt-8",pick=4,
                    name="Newly verified earlier passing",actualDeathDate="2026-05-10",
                    dateOfPassing="2026-05-12",points=2))
                member["score"] += 2
        computed = authority.apply_awarded_points(base,club)
        self.assertNotIn("ruleAwards",computed)
        result = authority.preserve_recorded_rule_awards(old, computed)
        self.assertEqual(result["ruleAwards"],[old_award])
        self.assertEqual(result["members"][0]["score"],7)
        self.assertEqual(result["ruleAwardHolds"],["prior_rule_award_needs_correction:2026-05-15"])
        self.assertEqual(authority.preserve_recorded_rule_awards(result,computed),result)
        base["members"][0]["picks"].append(dict(base["members"][0]["picks"][0],id="matt-9",pick=5,
            name="Later independently eligible passing",actualDeathDate="2026-06-15",
            dateOfPassing="2026-06-15",points=3))
        base["members"][0]["score"] += 3
        later = authority.preserve_recorded_rule_awards(result,authority.apply_awarded_points(base,club))
        self.assertEqual({a["pickId"]:a["points"] for a in later["ruleAwards"]},{"matt-3":2,"matt-9":21})
        self.assertEqual(later["ruleAwardHolds"],result["ruleAwardHolds"])

    def test_member_age_is_added_to_the_correct_season_with_private_kin(self):
        base, club = rule_fixture()
        club["memberPassings"]=[{"memberId":"matt","diedOn":"2026-05-15","age":87}]
        revised = authority.apply_awarded_points(base,club)
        own = next(a for a in revised["ruleAwards"] if a["kind"]=="member_passing")
        self.assertEqual((own["points"],own["beneficiary"]),(87,"next_of_kin"))
        self.assertEqual(revised["members"][0]["score"],92)
        self.assertEqual(list(sync.newly_reported_deaths(base,revised)),[])
        self.assertEqual(authority.competition_year_for_member({
            "memberId":"matt","diedOn":"2027-01-15","age":87}),2026)
        self.assertEqual(authority.competition_year_for_member({
            "memberId":"matt","diedOn":"2027-01-15","age":87,"diedAt":"2027-01-15T20:00:00-05:00"}),2027)

    def test_frozen_roster_rejects_replacement_but_permits_existing_death_and_removal(self):
        base, club = rule_fixture()
        club["memberPassings"]=[{"memberId":"matt","diedOn":"2026-05-14","age":90}]
        edited=copy.deepcopy(base)
        edited["members"][0]["picks"][0]["name"]="Unapproved new selection"
        with self.assertRaisesRegex(ValueError,"redraft"):
            authority.check_frozen_roster(base,edited,club)
        edited=copy.deepcopy(base)
        edited["members"][0]["picks"].pop(0)
        authority.check_frozen_roster(base,edited,club)


class GitHubAuthorityTests(unittest.TestCase):
    def test_initial_register_empty_and_strict(self):
        self.assertEqual(authority.validated_corrections({"schemaVersion":1,"pointsCorrections":[]}),[])
        with self.assertRaisesRegex(ValueError,"register"):
            authority.validated_corrections({"schemaVersion":2,"pointsCorrections":[]})
    def test_correction_overrides_imported_points_and_recalculates_standings(self):
        source = awarded()
        corrected = authority.apply_awarded_points(source,ledger())
        self.assertEqual(source["members"][0]["score"],4)
        self.assertEqual(source["members"][0]["picks"][0]["points"],4)
        self.assertEqual(corrected["members"][0]["score"],7)
        self.assertEqual(corrected["members"][0]["picks"][0]["points"],7)
        self.assertEqual(authority.apply_awarded_points(source,ledger()),corrected)
        self.assertEqual(authority.apply_awarded_points(corrected,ledger()),corrected)

    def test_negative_award_correction_for_over_centenary_passing(self):
        source = awarded()
        original = copy.deepcopy(source)
        corrected = authority.apply_awarded_points(source, ledger(-18))
        self.assertEqual(corrected["members"][0]["score"], -18)
        self.assertEqual(corrected["members"][0]["picks"][0]["points"], -18)
        self.assertEqual(source, original, "signed imported points must remain unchanged")
        self.assertEqual(list(sync.newly_reported_deaths(source, corrected)), [],
                         "score correction must never announce a new passing")

    def test_repeat_sheet_import_cannot_reverse_git_authorised_award(self):
        previous = awarded()
        sheet = copy.deepcopy(previous)
        original, original_cells = sync.importer.import_data, sync.sheets_api_cells
        try:
            sync.sheets_api_cells = lambda _: {"LEADERBOARD":{"A1":{"value":2026}}}
            sync.importer.import_data = lambda *args, **kwargs: copy.deepcopy(sheet)
            status, result, confirmed = sync.prepare(
                {},previous,[],"2026-10-21T22:00:00Z",
                allow_research=False, corrections=ledger())
            self.assertTrue(status["publish"])
            self.assertEqual(result["members"][0]["score"],7)
            self.assertIsNone(confirmed)

            # A later Sheet import still shows the old four points.
            status, result2, confirmed2 = sync.prepare(
                {},result,[],"2026-10-21T22:00:30Z",
                allow_research=False, corrections=ledger())
            self.assertFalse(status["publish"])
            self.assertIsNone(result2)
            self.assertIsNone(confirmed2)
        finally:
            sync.importer.import_data, sync.sheets_api_cells = original, original_cells

    def test_january_source_hold_does_not_reject_a_github_only_award_correction(self):
        previous, sheet = awarded(), awarded()
        sheet["asOf"]="2027-01-16"
        original, original_cells, original_clock = sync.importer.import_data, sync.sheets_api_cells, sync.datetime
        class FrozenJanuaryClock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime(2027, 1, 17, tzinfo=tz)
        try:
            sync.datetime = FrozenJanuaryClock
            sync.sheets_api_cells = lambda _: {"LEADERBOARD":{"A1":{"value":2026}}}
            sync.importer.import_data = lambda *args, **kwargs: copy.deepcopy(sheet)
            status, published, _ = sync.prepare({},previous,[],"2027-01-16T22:00:00Z",
                                                allow_research=False,corrections=ledger())
            self.assertTrue(status["publish"])
            self.assertEqual(published["members"][0]["score"],7)
            sheet["members"][0]["picks"][0]["name"]="Unauthorised Sheet identity change"
            status, unpublished, _ = sync.prepare(
                {},previous,[],"2027-01-16T22:00:00Z",
                allow_research=False,corrections=ledger())
            self.assertEqual(status["status"], "review_required")
            self.assertFalse(status["publish"])
            self.assertIsNone(unpublished)
        finally:
            sync.importer.import_data, sync.sheets_api_cells, sync.datetime = original, original_cells, original_clock

    def test_newly_reported_passing_cannot_be_created_by_score_only_correction(self):
        source = awarded()
        changed = authority.apply_awarded_points(source,ledger())
        self.assertEqual(list(sync.newly_reported_deaths(source,changed)),[])
        self.assertEqual(changed["members"][0]["picks"][0]["actualDeathDate"],"2026-10-05")

    def test_wrong_source_identity_and_unauthorised_picks_fail_closed(self):
        for field,value in [("name","Different celebrity"),
                            ("born","1940-01-01"),
                            ("pickId","matt-10")]:
            broken=ledger()
            broken["pointsCorrections"][0][field]=value
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError,"identity changed|not in published season"):
                    authority.apply_awarded_points(awarded(),broken)
        unawarded=awarded()
        unawarded["members"][0]["picks"][0]["counted"]=False
        with self.assertRaisesRegex(ValueError,"award unrecorded"):
            authority.apply_awarded_points(unawarded,ledger())

    def test_correction_validation_and_unique_selection_guard(self):
        template=ledger()
        for field,value in [("memberId","seventh-member"),("points",True),
                            ("points",-1001),("points",1001),
                            ("born","2026-02-31"),("seasonYear",True)]:
            bad=copy.deepcopy(template)
            bad["pointsCorrections"][0][field]=value
            with self.subTest(field=field):
                with self.assertRaises(ValueError): authority.validated_corrections(bad)
        bad=copy.deepcopy(template)
        duplicate=copy.deepcopy(bad["pointsCorrections"][0])
        bad["pointsCorrections"].append(duplicate)
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            authority.validated_corrections(bad)
        bad["pointsCorrections"][1]["pickId"]="matt-10"
        bad["pointsCorrections"][1]["points"]=8
        self.assertEqual(len(authority.validated_corrections(bad)),2)
        bad["pointsCorrections"][1]["privateNotes"]="Never add private text"
        with self.assertRaisesRegex(ValueError,"Invalid"):
            authority.validated_corrections(bad)

    def test_other_season_entries_do_not_leak_into_new_picks(self):
        new=awarded()
        new["year"]=2027
        self.assertEqual(authority.apply_awarded_points(new,ledger()),new)

if __name__ == "__main__":
    unittest.main()
