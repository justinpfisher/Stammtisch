"""Conservative, no-key public-source research for new Celebration death reports.

Wikidata alone is never treated as proof. A matching identity, dated Wikidata
statement and TWO independently published, readable reports are required.
If they are absent or inaccessible the caller must request human review.
No private workbook content is sent anywhere beyond the already-public name/DOB.
"""
from datetime import date, datetime, timezone, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
from html import unescape
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
import json
import re
import unicodedata

API = "https://www.wikidata.org/w/api.php"
UA = "StammtischCoLWebsiteSync/1.0 (public-source verification; https://stammtischbrewery.com/)"
# Deliberately small list. Two distinct news organisations must be checked.
PUBLISHERS = {
    "reuters.com": "Reuters",
    "apnews.com": "Associated Press",
    "bbc.com": "BBC",
    "bbc.co.uk": "BBC",
    "cbc.ca": "CBC",
    "npr.org": "NPR",
    "nytimes.com": "The New York Times",
    "theguardian.com": "The Guardian",
    "washingtonpost.com": "The Washington Post",
    "theglobeandmail.com": "The Globe and Mail",
    "people.com": "People",
    "variety.com": "Variety",
    "hollywoodreporter.com": "The Hollywood Reporter",
    "nbcnews.com": "NBC",
    "cnn.com": "CNN",
    "nba.com": "NBA",
    "latimes.com": "Los Angeles Times",
}

def norm(value):
    s = unicodedata.normalize("NFKD", str(value)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", "".join(x for x in s if not unicodedata.combining(x))).strip()

def source_publisher(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            return None
        host = (parsed.hostname or "").lower()
        for root, publisher in PUBLISHERS.items():
            if host == root or host.endswith("." + root):
                return publisher
    except ValueError:
        pass
    return None

def fetch_json(params):
    url = API + "?" + urlencode({**params, "format": "json"})
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urlopen(request, timeout=12) as response:
        if response.status != 200:
            raise ValueError("Source lookup did not succeed")
        return json.loads(response.read(900000))

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class TimingArticle(HTMLParser):
    """Keep visible article prose and explicit original publication instants."""
    def __init__(self, raw):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.publications = set()
        self.hidden = 0
        self.ld = None
        self.feed(raw)

    def publication(self, value):
        if isinstance(value, str) and re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})", value):
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                self.publications.add(stamp)
            except ValueError:
                pass

    def structured(self, obj):
        if isinstance(obj, list):
            for item in obj:
                self.structured(item)
        elif isinstance(obj, dict):
            types = obj.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if isinstance(types, list) and any(isinstance(t, str) and t.endswith("Article") for t in types):
                self.publication(obj.get("datePublished"))
            if "@graph" in obj:
                self.structured(obj["@graph"])

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "nav", "aside", "footer", "header"):
            self.hidden += 1
        if tag in ("p", "article", "div", "br"):
            self.parts.append("\n")
        if tag == "script" and a.get("type") == "application/ld+json":
            self.ld = []
        if tag == "meta" and (a.get("property") or a.get("name") or a.get("itemprop")) in (
                "article:published_time", "datePublished", "pubdate"):
            self.publication(a.get("content"))
        if tag == "time" and a.get("itemprop") == "datePublished":
            self.publication(a.get("datetime"))

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            try:
                self.structured(json.loads("".join(self.ld)))
            except (ValueError, TypeError):
                pass
            self.ld = None
        if tag in ("script", "style", "nav", "aside", "footer", "header"):
            self.hidden = max(0, self.hidden - 1)
        if tag in ("p", "article", "div"):
            self.parts.append("\n")

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        elif not self.hidden:
            self.parts.append(data)


# Only unambiguous locations explicitly attached to the death statement.
# Otherwise retain a publication proxy, never the outlet's assumed timezone.
DEATH_ZONES = {"london england": "Europe/London", "london united kingdom": "Europe/London",
               "london uk": "Europe/London", "toronto ontario": "America/Toronto",
               "new york city": "America/New_York", "los angeles california": "America/Los_Angeles",
               "omaha nebraska": "America/Chicago", "paris france": "Europe/Paris"}


def article_timing(raw, name, actual, url):
    """Supplementary evidence; uncertainty in timing must not block a death."""
    try:
        page = TimingArticle(raw)
        day = date.fromisoformat(actual)
        published = next(iter(page.publications)) if len(page.publications) == 1 else None
        label = source_publisher(url) or urlsplit(url).hostname
        provenance = {"sourceUrl": url, "sourceLabel": label,
                      "verifiedOn": datetime.now(timezone.utc).date().isoformat()}
        proxy = None
        if published and day-timedelta(days=1) <= published.date() <= day+timedelta(days=7) and published <= datetime.now(timezone.utc):
            proxy = {"kind": "publication-proxy", "at": published.isoformat(), **provenance}
        # Match a named subject with an explicitly stated death place and time
        # in the same sentence/paragraph. No pronoun/relative or metadata-time
        # inference. More complex reporting remains eligible for manual review.
        person = re.escape(norm(name))
        weekday = day.strftime("%A").lower()
        for paragraph in "".join(page.parts).splitlines():
            sentence = norm(paragraph)
            if re.search(r"\b(?:hoax|rumou?r|denied|false|unconfirmed|fictional)\b", sentence):
                continue
            match = re.search(r"(?:^| )" + person +
                              r" (?:has died|died|passed away)(?: peacefully)? (.{1,170})", sentence)
            if not match:
                continue
            tail = match.group(1)
            locs = [city for city in DEATH_ZONES if re.search(r"\bin " + city + r"\b", tail)]
            if len(locs) != 1:
                continue
            local_zone = ZoneInfo(DEATH_ZONES[locs[0]])
            if published is None or published.astimezone(local_zone).date() != day:
                continue
            clock = re.match(r"(?:(?:on )?" + weekday +
                             r" )?at (?:about |around |approximately )?(\d{1,2})(?: (\d{2}))? (a m|p m|am|pm)(?: |$)", tail)
            if clock:
                hour, minute = int(clock.group(1)), int(clock.group(2) or 0)
                if 1 <= hour <= 12 and minute < 60:
                    hour = hour % 12 + (12 if clock.group(3).replace(" ", "") == "pm" else 0)
                    stamp = datetime.combine(day, datetime.min.time(), tzinfo=local_zone).replace(hour=hour, minute=minute)
                    # Ambiguous/nonexistent local times during DST transitions
                    # cannot be promoted even as a reported-clock estimate.
                    if stamp.utcoffset() == stamp.replace(fold=1).utcoffset() and stamp <= published:
                        return {"kind": "reported-time", "at": stamp.isoformat(), **provenance}
            phrase = re.match(r"(?:(?:on )?" + weekday + r"|this) (morning|afternoon|evening)\b", tail)
            if phrase:
                hours = {"morning": (0, 12), "afternoon": (12, 18), "evening": (18, 24)}
                a, b = hours[phrase.group(1)]
                origin = datetime.combine(day, datetime.min.time(), tzinfo=local_zone)
                start, end = origin+timedelta(hours=a), origin+timedelta(hours=b)
                if start.astimezone(timezone.utc) > published:
                    continue
                if end > published:
                    end = published.astimezone(local_zone)
                if end > start:
                    return {"kind": "reported-window", "startAt": start.isoformat(),
                            "endAt": end.isoformat(), **provenance}
        return proxy
    except (ValueError, TypeError, OSError, OverflowError):
        return None


def best_timing(candidates):
    candidates = [t for t in candidates if t]
    def instant(s):
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    reported = [t for t in candidates if t["kind"] in ("reported-time", "reported-window")]
    if reported:
        ranges = [(instant(t.get("startAt", t.get("at"))),
                   instant(t.get("endAt", t.get("at"))), t) for t in reported]
        if max(a for a, _, _ in ranges) <= min(b for _, b, _ in ranges):
            return min(ranges, key=lambda r: r[1]-r[0])[2]
    proxies = [t for t in candidates if t["kind"] == "publication-proxy"]
    return min(proxies, key=lambda t: instant(t["at"])) if proxies else None


def article_supports(url, name, death_date, timings=None):
    """Treat inaccessible pages and dates absent from page content as unverified."""
    if not source_publisher(url):
        return False
    try:
        request = Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
        # Don't follow editorial redirects to an untrusted origin.
        with build_opener(NoRedirect()).open(request, timeout=9) as response:
            if response.status != 200 or "text/html" not in response.headers.get("Content-Type", ""):
                return False
            raw = response.read(900000).decode("utf-8", errors="replace")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False
    body = unescape(re.sub(r"<[^>]+>", " ", raw))
    normal = norm(body)
    person = norm(name)
    if person not in normal:
        return False
    day = date.fromisoformat(death_date)
    formats = (day.strftime("%Y-%m-%d"), day.strftime("%B %d, %Y"),
               day.strftime("%d %B %Y"), day.strftime("%B %d %Y"))
    # A generic site-wide date or unrelated sidebar obituary is not evidence.
    variants = set(formats)
    for x in formats:
        variants.add(re.sub(r"\b0([1-9])\b", r"\1", x))
    normalized_dates = {norm(x) for x in variants}
    death_words = re.compile(r"\b(?:died|death|passes away|passed away|obituary|has died)\b")
    for person_match in re.finditer(re.escape(person), normal):
        passage = normal[max(0, person_match.start() - 220):person_match.end() + 420]
        if death_words.search(passage) and any(x in passage for x in normalized_dates):
            if timings is not None:
                timings.append(article_timing(raw, name, death_date, url))
            return True
    return False

def claim_date(claim):
    try:
        if claim.get("rank") == "deprecated":
            return None
        value = claim["mainsnak"]["datavalue"]["value"]
        if value["precision"] < 11:
            return None
        raw = value["time"]
        if not re.fullmatch(r"\+\d{4}-\d{2}-\d{2}T00:00:00Z", raw):
            return None
        return date.fromisoformat(raw[1:11]).isoformat()
    except (KeyError, ValueError, TypeError):
        return None

def research(name, born, known_on=None):
    """Return one independently corroborated confirmation, or None. No guesses."""
    try:
        candidate_ids = [x["id"] for x in fetch_json({
            "action":"wbsearchentities", "search":name, "language":"en",
            "type":"item", "limit":10}).get("search", []) if norm(x.get("label")) == norm(name)]
        if not candidate_ids:
            return None
        entities = fetch_json({"action":"wbgetentities", "ids":"|".join(candidate_ids),
                               "props":"claims|labels|aliases", "languages":"en"}).get("entities", {})
        for item_id in candidate_ids:
            entity = entities.get(item_id, {})
            labels = [entity.get("labels", {}).get("en", {}).get("value", "")]
            labels += [x.get("value", "") for x in entity.get("aliases", {}).get("en", [])]
            if norm(name) not in {norm(x) for x in labels}:
                continue
            claims = entity.get("claims", {})
            if born not in {claim_date(c) for c in claims.get("P569", [])}:
                continue
            dated = [c for c in claims.get("P570", []) if claim_date(c)]
            if len({claim_date(c) for c in dated}) != 1:
                continue
            actual = claim_date(dated[0])
            if not actual or actual > date.today().isoformat() or actual < born:
                continue
            if known_on and actual > known_on:
                continue  # the group can't have discovered the death before it occurred
            references = []
            for c in dated:
                for ref in c.get("references", []):
                    for snak in ref.get("snaks", {}).get("P854", []):
                        url = snak.get("datavalue", {}).get("value")
                        if isinstance(url, str) and source_publisher(url):
                            references.append(url)
            verified = []
            publishers = set()
            timings = []
            for url in list(dict.fromkeys(references))[:6]:
                publisher = source_publisher(url)
                if publisher in publishers:
                    continue
                if article_supports(url, name, actual, timings):
                    verified.append(url)
                    publishers.add(publisher)
            if len(publishers) >= 2:
                result = {"actualDeathDate":actual, "sourceUrl":verified[0],
                          "sourceLabel":"Verified reports: " + " and ".join(sorted(publishers)),
                          "verifiedOn":datetime.now(timezone.utc).date().isoformat(),
                          "evidenceUrls":verified, "evidenceMethod":"Exact Wikidata identity and date, plus two independent articles"}
                timing = best_timing(timings)
                if timing:
                    result["deathTiming"] = timing
                return result
        return None
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
