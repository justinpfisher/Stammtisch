import importlib.util
import json
import pathlib
import unittest

SPEC = importlib.util.spec_from_file_location(
    "web_research", pathlib.Path(__file__).parents[1] / "scripts/research-col-death-web.py")
web = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(web)

NAME, BORN, DEATH = "Fictional Sample", "1933-03-14", "2026-11-10"
URL1, URL2, BIO = "https://www.cbsnews.com/story/example", "https://www.afp.com/story/example", "https://www.britannica.com/biography/example"
QUOTE = "Fictional Sample died Tuesday at home, the family said."
BIRTH = "Fictional Sample was born on March 14, 1933."


def article(text, day="2026-11-10", author="Staff reporter"):
    return web.Article(f'<html><head><title>{NAME}</title><meta property="article:published_time" content="{day}T12:00:00Z"><meta name="author" content="{author}"></head><body><p>{text}</p></body></html>')


def response(urls=None):
    payload = {"actualDeathDate": DEATH, "identity": {"url": BIO, "quote": BIRTH},
               "reports": [{"url": URL1, "quote": QUOTE}, {"url": URL2, "quote": QUOTE}]}
    return {"status": "completed", "output": [
        {"type": "web_search_call", "status": "completed",
         "action": {"sources": [{"url": u} for u in (urls or [BIO, URL1, URL2])]}},
        {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": json.dumps(payload)}]}]}


class WebResearchTests(unittest.TestCase):
    def test_grounded_relative_date_and_identity(self):
        pages = {BIO: article(BIRTH), URL1: article(QUOTE), URL2: article(QUOTE)}
        result = web.grounded_candidate(response(), NAME, BORN, DEATH,
                                       lambda url, _: pages[url])
        self.assertEqual(result["actualDeathDate"], DEATH)
        self.assertEqual(result["evidenceUrls"], [URL1, URL2])
        self.assertEqual(result["identitySourceUrl"], BIO)

    def test_ungrounded_url_or_wrong_identity_fails(self):
        pages = {BIO: article(BIRTH), URL1: article(QUOTE), URL2: article(QUOTE)}
        reader = lambda url, _: pages[url]
        self.assertIsNone(web.grounded_candidate(response([BIO, URL1]), NAME, BORN, DEATH, reader))
        self.assertIsNone(web.grounded_candidate(response(), NAME, "1934-03-14", DEATH, reader))
        pages[URL2] = article("Different news.")
        self.assertIsNone(web.grounded_candidate(response(), NAME, BORN, DEATH, reader))

    def test_relative_date_requires_actual_anchor_and_no_hoax(self):
        self.assertTrue(web.death_matches(article(QUOTE), NAME, DEATH, QUOTE))
        self.assertFalse(web.death_matches(article(QUOTE, "2026-11-09"), NAME, DEATH, QUOTE))
        self.assertFalse(web.death_matches(web.Article(f"<title>{NAME}</title><p>{QUOTE}</p>"),
                                           NAME, DEATH, QUOTE))
        bad = "Fictional Sample died Tuesday was an unconfirmed rumour."
        self.assertFalse(web.death_matches(article(bad), NAME, DEATH, bad))

    def test_explicit_abbreviated_date(self):
        quote = "Fictional Sample died on Nov. 10, 2026."
        self.assertTrue(web.death_matches(article(quote), NAME, DEATH, quote))

    def test_conflicting_explicit_dates_cannot_use_weekday_or_partial_fallback(self):
        for quote in ("Fictional Sample died on November 10, 2025.",
                      "Fictional Sample died on November 9, 2026; the funeral will be Tuesday.",
                      "Fictional Sample died on November 10, 2025, a Tuesday."):
            with self.subTest(quote=quote):
                self.assertFalse(web.death_matches(article(quote), NAME, DEATH, quote))
        page = article("Fictional Sample died on November 10, 2025.")
        self.assertFalse(web.death_matches(page, NAME, DEATH, "Fictional Sample died on November 10"))

    def test_selected_person_must_be_deceased_not_a_relative(self):
        for quote in ("Fictional Sample said his mother died on November 10, 2026.",
                      "Fictional Sample's brother died on November 10, 2026.",
                      "Fictional Sample announced that another actor died Tuesday."):
            with self.subTest(quote=quote):
                self.assertFalse(web.death_matches(article(quote), NAME, DEATH, quote))
        self.assertFalse(web.identity_matches(
            article("Fictional Sample said his mother was born on March 14, 1933."),
            NAME, BORN, "Fictional Sample said his mother was born on March 14, 1933."))

    def test_syndicated_copy_is_not_independent(self):
        pages = {BIO: article(BIRTH), URL1: article(QUOTE, author="Reuters"),
                 URL2: article(QUOTE, author="Reuters")}
        self.assertIsNone(web.grounded_candidate(response(), NAME, BORN, DEATH,
                                                 lambda url, _: pages[url]))

    def test_untrusted_hosts_and_ports(self):
        self.assertIsNone(web.publisher("https://www.cbsnews.com.evil.example/story"))
        self.assertIsNone(web.publisher("https://www.cbsnews.com:444/story"))
        self.assertIsNone(web.publisher("https://user@www.cbsnews.com/story"))

    def test_consumed_or_ambiguous_attempt_is_not_repeated(self):
        state = {"version": 1, "attempts": {}}
        candidates = [(NAME, BORN, DEATH)]
        planned = web.reserve(state, candidates, "2026-11")
        self.assertEqual(planned, [[NAME, BORN, DEATH]])
        calls = []
        def uncertain(name, born, key):
            calls.append((name, born))
            raise TimeoutError()
        web.run_reserved(state, planned, "fixture", uncertain)
        self.assertEqual(len(calls), 1)
        self.assertEqual(web.reserve(state, candidates, "2026-11"), [])
        self.assertIsNone(web.cached_evidence(state, NAME, BORN, DEATH))

    def test_month_and_batch_bounds(self):
        state = {"version": 1, "attempts": {}}
        candidates = [(f"Fictional {i}", BORN, DEATH) for i in range(12)]
        for _ in range(4):
            self.assertEqual(len(web.reserve(state, candidates, "2026-11")), 2)
        self.assertEqual(web.reserve(state, candidates, "2026-11"), [])
