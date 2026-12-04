#!/usr/bin/env python3
"""Daily watchlist reader.

Reads the public job list of every company in companies.csv straight from the
hiring system behind its career page, keeps data/AI jobs in Germany that a
graduate could apply for, scores them, and writes the results to results/.

Standard library only. Run:  python watch.py
"""
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
UA = "job-watchlist/1.0 (personal job search)"
TODAY = dt.datetime.now(dt.timezone.utc).date()
TIMEOUT = 25
WORKERS = 12
REPROBE_DAYS = 7  # how often to retry companies whose job list was not found


# ----------------------------------------------------------------- fetching
def fetch(url, data=None, headers=None):
    """Return (status, text). status 0 means the request failed."""
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def strip_html(s):
    s = html.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", ". ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def iso_day(v):
    """Turn any date value the hiring systems use into YYYY-MM-DD (or None)."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        try:
            secs = v / 1000 if v > 1e11 else v
            return dt.datetime.fromtimestamp(secs, dt.timezone.utc).date().isoformat()
        except Exception:
            return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(v))
    return m.group(1) if m else None


def job(title, location, url, posted, desc):
    return {"title": (title or "").strip(), "location": (location or "").strip(),
            "url": url or "", "posted": iso_day(posted), "desc": desc or ""}


# ----------------------------------------------------------------- readers
# Each reader returns None when the company is not on that system,
# otherwise a list of jobs (possibly empty).
def read_greenhouse(slug):
    st, body = fetch(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
    if st != 200:
        return None
    out = []
    for j in json.loads(body).get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        out.append(job(j.get("title"), loc, j.get("absolute_url"),
                       j.get("first_published") or j.get("updated_at"),
                       strip_html(j.get("content"))))
    return out


def read_lever(slug):
    for host in ("api.lever.co", "api.eu.lever.co"):
        st, body = fetch(f"https://{host}/v0/postings/{slug}?mode=json")
        if st != 200:
            continue
        data = json.loads(body)
        if not isinstance(data, list):
            continue
        out = []
        for j in data:
            cat = j.get("categories") or {}
            locs = [cat.get("location", "")] + list(cat.get("allLocations") or [])
            if j.get("country"):
                locs.append(str(j["country"]))
            desc = (j.get("descriptionPlain") or "") + " " + " ".join(
                strip_html(x.get("content")) for x in (j.get("lists") or []))
            desc += " " + (j.get("additionalPlain") or "")
            out.append(job(j.get("text"), "; ".join(dict.fromkeys(x for x in locs if x)),
                           j.get("hostedUrl"), j.get("createdAt"), desc))
        return out
    return None


def read_ashby(slug):
    st, body = fetch(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    if st != 200:
        return None
    out = []
    for j in json.loads(body).get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location", "")]
        locs += [x.get("location", "") for x in (j.get("secondaryLocations") or [])]
        country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
        if country:
            locs.append(country)
        out.append(job(j.get("title"), "; ".join(x for x in locs if x), j.get("jobUrl"),
                       j.get("publishedAt"),
                       j.get("descriptionPlain") or strip_html(j.get("descriptionHtml"))))
    return out


def read_personio(slug):
    for tld in ("de", "com"):
        st, body = fetch(f"https://{slug}.jobs.personio.{tld}/xml?language=en")
        if st != 200 or "<workzag-jobs" not in body:
            continue
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            continue
        out = []
        for p in root.iter("position"):
            offices = [p.findtext("office") or ""]
            offices += [o.text or "" for o in p.findall("./additionalOffices/office")]
            desc = " ".join(strip_html(v.text) for v in p.iter("value"))
            pid = p.findtext("id")
            out.append(job(p.findtext("name"), "; ".join(x for x in offices if x),
                           f"https://{slug}.jobs.personio.{tld}/job/{pid}?language=en",
                           p.findtext("createdAt"), desc))
        return out
    return None


def read_recruitee(slug):
    st, body = fetch(f"https://{slug}.recruitee.com/api/offers/")
    if st != 200:
        return None
    try:
        offers = json.loads(body).get("offers", [])
    except Exception:
        return None
    out = []
    for j in offers:
        loc = ", ".join(x for x in (j.get("city"), j.get("country")) if x) or j.get("location", "")
        desc = strip_html(j.get("description")) + " " + strip_html(j.get("requirements"))
        out.append(job(j.get("title"), loc, j.get("careers_url"),
                       j.get("published_at") or j.get("created_at"), desc))
    return out


def read_workable(slug):
    st, body = fetch(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
    if st != 200:
        return None
    try:
        jobs = json.loads(body).get("jobs", [])
    except Exception:
        return None
    out = []
    for j in jobs:
        loc = ", ".join(x for x in (j.get("city"), j.get("country")) if x)
        out.append(job(j.get("title"), loc, j.get("url") or j.get("shortlink"),
                       j.get("published_on") or j.get("created_at"),
                       strip_html(j.get("description"))))
    return out


def read_smartrecruiters(slug):
    st, body = fetch(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=de&limit=100")
    if st != 200:
        return None
    try:
        data = json.loads(body)
    except Exception:
        return None
    if not data.get("totalFound"):
        return None  # unknown companies also answer with an empty list
    out = []
    for j in data.get("content", []):
        loc = j.get("location") or {}
        out.append(job(j.get("name"), f"{loc.get('city', '')}, Germany",
                       f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}",
                       j.get("releasedDate"), ""))
    return out


def read_workday(spec):
    """spec is 'tenant|wdN|site', e.g. 'embl|wd103|EMBL'."""
    try:
        tenant, wd, site = [x.strip() for x in spec.split("|")]
    except ValueError:
        return None
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    out, offset = [], 0
    while offset < 400:
        payload = json.dumps({"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""}).encode()
        st, body = fetch(f"{base}/wday/cxs/{tenant}/{site}/jobs", data=payload,
                         headers={"Content-Type": "application/json"})
        if st != 200:
            return None if offset == 0 else out
        posts = json.loads(body).get("jobPostings", [])
        for j in posts:
            out.append(job(j.get("title"), j.get("locationsText"),
                           f"{base}/en-US/{site}{j.get('externalPath', '')}",
                           workday_date(j.get("postedOn")), ""))
        if len(posts) < 20:
            break
        offset += 20
    return out


def workday_date(text):
    """'Posted Today', 'Posted Yesterday', 'Posted 3 Days Ago', 'Posted 30+ Days Ago'."""
    t = (text or "").lower()
    if "today" in t:
        return TODAY.isoformat()
    if "yesterday" in t:
        return (TODAY - dt.timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s+day", t)
    return (TODAY - dt.timedelta(days=int(m.group(1)))).isoformat() if m else None


ANCHOR_RE = re.compile(r"<a\b[^>]*?href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_robots = {}


def allowed_by_robots(url):
    """Career pages are public, but a site's robots.txt 'do not read' is respected."""
    parts = urllib.parse.urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    if root not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        st, body = fetch(root + "/robots.txt")
        rp.parse(body.splitlines() if st == 200 else [])
        _robots[root] = rp
    return _robots[root].can_fetch(UA, url)


def render_with_browser(url):
    """For career pages that only show jobs after JavaScript runs."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return ""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(user_agent=UA)
            page.goto(url, wait_until="networkidle", timeout=45000)
            content = page.content()
            browser.close()
            return content
    except Exception:
        return ""


def read_page(urls, use_browser=False):
    """Read one or more career pages (space separated) and pull out job links."""
    out, seen, any_ok = [], set(), False
    for url in urls.split():
        if not allowed_by_robots(url):
            continue
        body = render_with_browser(url) if use_browser else fetch(url)[1]
        if not body:
            continue
        any_ok = True
        for m in ANCHOR_RE.finditer(body):
            href, inner = m.group(1), m.group(2)
            # the text between this link and the next one usually holds the city
            after = re.split(r"<a\b", body[m.end():m.end() + 400], maxsplit=1, flags=re.I)[0]
            title = re.split(r"\s*\.\s+\.", strip_html(inner))[0].strip(" .")
            if not (8 <= len(title) <= 140) or not RELEVANT_RE.search(title):
                continue
            link = urllib.parse.urljoin(url, html.unescape(href))
            if link in seen:
                continue
            seen.add(link)
            near = GERMANY_RE.search(strip_html(after)) or GERMANY_RE.search(title)
            out.append(job(title, near.group(0).title() if near else "", link, None, ""))
    if not any_ok:
        return None
    # Open the most promising job pages to read their text (language, German, years).
    opened = 0
    for j in out:
        if opened >= 12:
            break
        if j["location"] and not SENIOR_RE.search(j["title"]) and not ENROL_RE.search(j["title"]):
            if allowed_by_robots(j["url"]):
                j["desc"] = strip_html(fetch(j["url"])[1])[:20000]
                opened += 1
    return out


def read_page_js(urls):
    return read_page(urls, use_browser=True)


READERS = {
    "workday": read_workday, "page": read_page, "page_js": read_page_js,
    "greenhouse": read_greenhouse, "lever": read_lever, "ashby": read_ashby,
    "personio": read_personio, "recruitee": read_recruitee,
    "workable": read_workable, "smartrecruiters": read_smartrecruiters,
}
PROBE_ORDER = ["greenhouse", "ashby", "lever", "personio", "recruitee", "workable", "smartrecruiters"]


# ----------------------------------------------------------------- filters
CITIES = """berlin munich münchen muenchen hamburg frankfurt stuttgart cologne köln koeln
düsseldorf duesseldorf dusseldorf leipzig dresden nuremberg nürnberg nuernberg hannover hanover
bremen essen dortmund bochum bonn münster muenster karlsruhe mannheim heidelberg freiburg
augsburg regensburg ulm würzburg wuerzburg erlangen jena potsdam kiel rostock darmstadt mainz
wiesbaden saarbrücken saarbruecken kaiserslautern aachen bielefeld gütersloh guetersloh
braunschweig wolfsburg göttingen goettingen tübingen tuebingen konstanz chemnitz magdeburg
erfurt kassel ingolstadt walldorf garching ludwigsburg neckarsulm leverkusen herzogenaurach
paderborn oldenburg osnabrück lübeck luebeck heilbronn reutlingen pforzheim offenbach
bruchsal ettlingen böblingen sindelfingen esslingen friedrichshafen passau bayreuth bamberg
koblenz trier wuppertal duisburg krefeld mönchengladbach gelsenkirchen halle cottbus
schwalbach eschborn ratingen neuss unterföhring ismaning ottobrunn planegg martinsried""".split()
GERMANY_RE = re.compile(r"\b(germany|deutschland|" + "|".join(map(re.escape, CITIES)) + r")\b", re.I)
REMOTE_EU_RE = re.compile(r"remote[^;]{0,25}(europe|eu\b|emea|dach)|\b(europe|emea|dach)\b[^;]{0,25}remote", re.I)

RELEVANT_RE = re.compile(
    r"\b(data|daten\w*|\w*analyst\w*|analytics|analytic|\w*analytiker\w*|scientist|science|"
    r"machine learning|ml|mlops|ai|ki|llm|nlp|genai|bi|business intelligence|insights?|"
    r"quantitative|quant|statistic\w*|statistik\w*|research engineer|applied scientist|"
    r"forward deployed)\b", re.I)
OFFTOPIC_RE = re.compile(
    r"\b(sales|account executive|account manager|recruit\w*|counsel|legal|lawyer|jurist\w*|"
    r"data protection|datenschutz\w*|privacy|payroll|customer success|customer support|"
    r"office manager|accountant|buchhalt\w*|marketing manager|data entry|datenerfass\w*|"
    r"data cent(er|re)s?|rechenzentrum|electrician|technician|techniker|business development|"
    r"representative|bdr|sdr|creative|video|talent|people|hr|co-?founder|founder|cto|ceo|planner|"
    r"migration|product owner|product manager|site reliability|sre|laser|radar|flight|freelance\w*|"
    r"partnerships?|gtm|investment|investor|controller|controlling|vertrieb\w*|einkauf\w*|"
    r"designer|copywriter|content|social media|community|events?|visiting|talent pool|"
    r"security controls|compliance|audit\w*|tax|steuer\w*)\b", re.I)
SENIOR_RE = re.compile(
    r"\b(senior|sr|staff|principal|lead|head|director|vp|vice president|manager|architect|"
    r"expert|experte|teamlead|team lead|teamleiter\w*|leiter\w*|leitung|chief|professor)\b", re.I)
OPTIONAL_SENIOR_RE = re.compile(r"\((senior|sr\.?|junior/senior|senior/junior)\)|junior\s*/\s*senior|\(junior\)", re.I)
JUNIOR_RE = re.compile(
    r"\b(junior|jr|graduate|trainee|associate|entry|entry-level|berufseinsteiger\w*|"
    r"early career|new grad|absolvent\w*|young professional)\b", re.I)
ENROL_RE = re.compile(
    r"\b(intern|interns|internship|\w*praktik\w*|\w*werkstudent\w*|working student|\w*student\w*|"
    r"thesis|\w*abschlussarbeit\w*|\w*masterarbeit\w*|\w*bachelorarbeit\w*|phd|doktorand\w*|promotion|"
    r"apprentice\w*|ausbildung|azubi|dual\w*|postdoc\w*)\b", re.I)
COMMON_TITLE_RE = re.compile(r"\b(data scientist|data analyst|data engineer|machine learning engineer|ml engineer|ai engineer)\b", re.I)

DE_WORDS = re.compile(r"\b(und|der|die|das|wir|mit|für|dich|deine|sie|ihre|eine|bei|uns|oder|sowie|kenntnisse)\b", re.I)
EN_WORDS = re.compile(r"\b(the|and|you|your|with|our|for|will|are|team|experience|skills|work)\b", re.I)
GERMAN_STRONG = re.compile(
    r"fluent|fluency|native|excellent|very good|business[- ]level|business[- ]fluent|proficien\w+|"
    r"strong|required|mandatory|must|\bc1\b|\bc2\b|verhandlungssicher|flie(ß|ss)end|sehr gut\w*|"
    r"muttersprach\w*|deutschkenntnisse", re.I)
GERMAN_SOFT = re.compile(
    r"\bplus\b|bonus|advantage|nice to have|nice-to-have|beneficial|not required|optional|asset|"
    r"not necessary|not a must|von vorteil|wünschenswert|preferred|desirable|basic", re.I)
YEARS_RE = re.compile(
    r"(\d{1,2})\s*(?:\+|-|–|to|bis)?\s*(?:\d{1,2})?\s*\+?\s*(?:years|yrs|year|jahre|jahren)\b", re.I)
BIG_CITY_RE = re.compile(r"\b(berlin|munich|münchen|muenchen)\b", re.I)


def language_of(text):
    """'en', 'de' or '' when there is no description to judge."""
    if len(text) < 200:
        return ""
    de, en = len(DE_WORDS.findall(text)), len(EN_WORDS.findall(text))
    return "de" if de > en else "en"


def german_needed(text):
    """'required', 'optional' or '' from the sentences that mention German."""
    verdict = ""
    for sent in re.split(r"(?<=[.!?;•])\s+", text):
        if not re.search(r"\b(german|deutsch\w*)\b", sent, re.I):
            continue
        if GERMAN_SOFT.search(sent):
            verdict = verdict or "optional"
        elif GERMAN_STRONG.search(sent):
            return "required"
    return verdict


def years_asked(text):
    nums = [int(m.group(1)) for m in YEARS_RE.finditer(text)]
    nums = [n for n in nums if 0 < n <= 15]
    return max(nums) if nums else None


def assess(j, company, city):
    """Return a result row, or None when the job is not worth showing."""
    title, loc = j["title"], j["location"]
    in_germany = bool(GERMANY_RE.search(loc)) or bool(GERMANY_RE.search(title))
    remote_eu = bool(REMOTE_EU_RE.search(loc))
    if not (in_germany or remote_eu):
        return None
    if not RELEVANT_RE.search(title) or OFFTOPIC_RE.search(title):
        return None
    if ENROL_RE.search(title):
        return None
    optional_senior = bool(OPTIONAL_SENIOR_RE.search(title))
    if SENIOR_RE.search(title) and not optional_senior:
        return None

    desc = j["desc"]
    marker = re.search(r"\(((?:[a-z]|div\.?)(?:/(?:[a-z]|div\.?)){2})\)", title, re.I)
    lang = language_of(desc) or ("de" if marker and "w" in marker.group(1).lower() else "")
    german = "required" if lang == "de" else german_needed(desc)
    years = years_asked(desc)
    age = (TODAY - dt.date.fromisoformat(j["posted"])).days if j["posted"] else None
    junior = bool(JUNIOR_RE.search(title))

    score, flags = 40, []
    if junior:
        score += 15; flags.append("junior title")
    elif not optional_senior:
        score += 5
    if age is not None:
        if age <= 2:
            score += 20; flags.append("posted in last 2 days")
        elif age <= 7:
            score += 12; flags.append("posted this week")
        elif age <= 14:
            score += 5
        elif age > 120:
            score -= 30; flags.append("posted over 4 months ago")
        elif age > 45:
            score -= 15; flags.append("old posting")
    if lang == "en":
        score += 10; flags.append("ad in English")
    elif lang == "de":
        score -= 15; flags.append("ad in German")
    if german == "required":
        score -= 30; flags.append("German required")
    elif german == "optional":
        flags.append("German a plus")
    if years is not None and years >= 3:
        score -= 25; flags.append(f"asks {years}+ years")
    elif years == 2:
        score -= 5; flags.append("asks 2 years")
    else:
        score += 5
    if not BIG_CITY_RE.search(loc):
        score += 5; flags.append("outside Berlin/Munich")
    if not COMMON_TITLE_RE.search(title):
        score += 5; flags.append("unusual title")
    if remote_eu and not in_germany:
        flags.append("remote Europe")

    return {"score": max(0, min(100, score)), "company": company, "title": title,
            "location": loc, "posted": j["posted"], "age_days": age, "language": lang,
            "german": german, "years": years, "flags": flags, "url": j["url"],
            "source": "company page", "text": desc[:6000]}


# ----------------------------------------------------------------- open job boards
# Boards that offer their listings for automatic reading. Each returns
# (list of (company, job), note-for-the-health-report).
BA_TERMS = ["Data Scientist", "Data Analyst", "Data Engineer", "Machine Learning", "AI Engineer",
            "Analytics Engineer", "Business Intelligence", "KI Entwickler"]


def board_arbeitnow():
    out, page = [], 1
    while page <= 15:
        st, body = fetch(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
        if st != 200:
            break
        try:
            data = json.loads(body)
        except Exception:
            break
        items = data.get("data", [])
        for j in items:
            loc = j.get("location") or ""
            if j.get("remote"):
                loc += "; Remote"
            desc = strip_html(j.get("description")) + " Tags: " + ", ".join(j.get("tags") or [])
            out.append((j.get("company_name") or "?", job(j.get("title"), loc, j.get("url"), j.get("created_at"), desc)))
        if not items or not (data.get("links") or {}).get("next"):
            break
        page += 1
    return out, f"{len(out)} listings read from {page} page(s)"


def board_arbeitsagentur():
    """The Federal Employment Agency's public job search (largest job list in Germany)."""
    out, seen, failed, last_status = [], set(), 0, None
    for term in BA_TERMS:
        q = urllib.parse.urlencode({"was": term, "size": 100, "page": 1, "veroeffentlichtseit": 7, "angebotsart": 1})
        st, body = fetch("https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs?" + q,
                         headers={"X-API-Key": "jobboerse-jobsuche"})
        if st != 200:
            failed += 1; last_status = st
            continue
        try:
            items = json.loads(body).get("stellenangebote") or []
        except Exception:
            failed += 1
            continue
        for j in items:
            ref = j.get("refnr")
            if not ref or ref in seen:
                continue
            seen.add(ref)
            ort = j.get("arbeitsort") or {}
            loc = ", ".join(x for x in (ort.get("ort"), ort.get("region"), "Germany") if x)
            out.append((j.get("arbeitgeber") or "?",
                        job(j.get("titel"), loc, f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}",
                            j.get("aktuelleVeroeffentlichungsdatum"), "")))
    why = f" (last error code {last_status})" if failed else ""
    return out, f"{len(out)} listings from {len(BA_TERMS) - failed} of {len(BA_TERMS)} searches{why}"


BOARDS = {"Arbeitnow": board_arbeitnow, "Bundesagentur fuer Arbeit": board_arbeitsagentur}


# ----------------------------------------------------------------- per company
FIXED = {"workday", "page", "page_js"}  # the id is an exact address, never guessed

CAREER_PAGE = {
    "greenhouse": "https://job-boards.greenhouse.io/{0}", "lever": "https://jobs.lever.co/{0}",
    "ashby": "https://jobs.ashbyhq.com/{0}", "personio": "https://{0}.jobs.personio.de",
    "recruitee": "https://{0}.recruitee.com", "workable": "https://apply.workable.com/{0}",
    "smartrecruiters": "https://jobs.smartrecruiters.com/{0}",
}


def career_page(ats, slug):
    if ats in ("page", "page_js"):
        return slug.split()[0]
    if ats == "workday" and slug.count("|") == 2:
        tenant, wd, site = slug.split("|")
        return f"https://{tenant}.{wd}.myworkdayjobs.com/{site}"
    return CAREER_PAGE[ats].format(slug) if ats in CAREER_PAGE else ""


def slug_variants(name, slug_field):
    seen, out = set(), []
    base = [s.strip() for s in slug_field.split("/") if s.strip()]
    if not base:
        base = [re.sub(r"[^a-z0-9]", "", name.lower())]
    for s in base:
        for v in (s, s.lower(), s.lower().replace("-", ""), re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")):
            if v and v not in seen:
                seen.add(v); out.append(v)
    return out


def read_company(row, resolved):
    """Return (name, info-for-health, jobs or None)."""
    name, city = row["name"], row["city"]
    known = resolved.get(name)
    today = TODAY.isoformat()

    if row["ats"] in FIXED:
        jobs = READERS[row["ats"]](row["slug"])
        status = "ok" if jobs else ("ok (no matching links)" if jobs is not None else "unreadable today")
        return name, {"ats": row["ats"], "slug": row["slug"], "status": status}, jobs

    if known and known.get("ats"):
        jobs = READERS[known["ats"]](known["slug"])
        if jobs is not None:
            return name, {"ats": known["ats"], "slug": known["slug"], "status": "ok"}, jobs
        # The saved location did not answer today. Keep it (it may be a short
        # outage) and only search again once it has failed for a week.
        failing = known.get("failing_since") or today
        if (TODAY - dt.date.fromisoformat(failing)).days < REPROBE_DAYS:
            return name, {"ats": known["ats"], "slug": known["slug"],
                          "status": "unreadable today", "failing_since": failing}, None
    elif known and known.get("not_found"):
        last = dt.date.fromisoformat(known["not_found"])
        if (TODAY - last).days < REPROBE_DAYS:
            return name, {"ats": "", "slug": "", "status": "not found (cached)", "not_found": known["not_found"]}, None

    order = ([row["ats"]] if row["ats"] in READERS else []) + [a for a in PROBE_ORDER if a != row["ats"]]
    empty_hit = None
    for ats in order:
        for slug in slug_variants(name, row["slug"]):
            jobs = READERS[ats](slug)
            if jobs is None:
                continue
            if jobs:
                return name, {"ats": ats, "slug": slug, "status": "ok"}, jobs
            empty_hit = empty_hit or (ats, slug)
    if empty_hit:
        return name, {"ats": empty_hit[0], "slug": empty_hit[1], "status": "ok (no open jobs)"}, []
    return name, {"ats": "", "slug": "", "status": "not found", "not_found": today}, None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)


def md_table(rows):
    lines = ["| Score | Job | Company | Where | Posted | Notes |", "|---|---|---|---|---|---|"]
    for r in rows:
        title = r["title"].replace("|", "/")
        lines.append(f"| {r['score']} | [{title}]({r['url']}) | {r['company']} | "
                     f"{r['location'].replace('|', '/')[:40]} | {r['posted'] or '?'} | "
                     f"{', '.join(r['flags'] + ['via ' + r.get('source', 'company page')])} |")
    return "\n".join(lines)


def main():
    with open(os.path.join(ROOT, "companies.csv"), encoding="utf-8") as f:
        companies = [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    limit = int(os.environ.get("WATCH_LIMIT", "0"))
    if limit:
        companies = companies[:limit]

    resolved_path = os.path.join(ROOT, "state", "resolved.json")
    seen_path = os.path.join(ROOT, "state", "seen.json")
    resolved = load_json(resolved_path, {})
    seen = load_json(seen_path, {})

    with ThreadPoolExecutor(WORKERS) as pool:
        outcomes = list(pool.map(lambda r: read_company(r, resolved), companies))

    city_of = {c["name"]: c["city"] for c in companies}
    results, health = [], []
    for name, info, jobs in outcomes:
        entry = {"ats": info["ats"], "slug": info["slug"]}
        for key in ("not_found", "failing_since"):
            if info.get(key):
                entry[key] = info[key]
        resolved[name] = entry
        kept = []
        for j in jobs or []:
            row = assess(j, name, city_of[name])
            if row:
                kept.append(row)
        germany = sum(1 for j in jobs or [] if GERMANY_RE.search(j["location"]))
        if info["status"] == "ok" and jobs and not germany and info["ats"] not in FIXED:
            info["status"] = "ok, but no jobs in Germany (check it is the right company)"
        health.append((name, city_of[name], info["status"], info["ats"], info["slug"],
                       len(jobs or []), germany, len(kept)))
        results.extend(kept)

    def key(company, title):
        c = re.sub(r"\b(gmbh|ag|se|inc|ltd|kg|co|germany|deutschland|group)\b|\.ai\b|[^a-z0-9]", "", company.lower())
        return c, re.sub(r"[^a-z0-9]", "", title.lower())
    have = {key(r["company"], r["title"]) for r in results}
    board_notes = []
    for board, reader in BOARDS.items():
        try:
            pairs, note = reader()
        except Exception as e:  # one broken board must not stop the run
            pairs, note = [], f"failed: {e}"
        added = 0
        for company, j in pairs:
            row = assess(j, company, "")
            if not row or key(company, row["title"]) in have:
                continue
            have.add(key(company, row["title"]))
            row["source"] = board
            if not j["desc"]:
                row["flags"].append("ad text not read, check language")
            results.append(row); added += 1
        board_notes.append(f"- {board}: {note}; {added} matching jobs added")

    today = TODAY.isoformat()
    if not any(h[2].startswith("ok") for h in health):
        print("No company job list could be read at all (network problem?). Nothing saved.")
        return 1
    handled = []
    try:
        with open(os.path.join(ROOT, "exclude.csv"), encoding="utf-8") as f:
            handled = [{k: (v or "").strip().lower() for k, v in x.items()} for x in csv.DictReader(f)]
    except FileNotFoundError:
        pass
    for r in results:
        ck = re.sub(r"[^a-z0-9]", "", r["company"].lower())
        for h in handled:
            if re.sub(r"[^a-z0-9]", "", h["company"]) in ck and h["title_contains"] in r["title"].lower():
                r["handled"] = h["reason"]
                r["flags"].append(h["reason"])
                break
        r["first_seen"] = seen.setdefault(r["url"], today)
        r["new_today"] = r["first_seen"] == today
    results.sort(key=lambda r: (-r["score"], r["company"], r["title"]))

    out = os.path.join(ROOT, "results")
    os.makedirs(out, exist_ok=True)
    save_json(os.path.join(out, "latest.json"), {"date": today, "jobs": results})
    save_json(resolved_path, resolved)
    save_json(seen_path, seen)

    readable = sum(1 for h in health if h[2].startswith("ok"))
    top = [r for r in results if r["score"] >= 60]
    new = [r for r in results if r["new_today"]]
    with open(os.path.join(out, "latest.md"), "w", encoding="utf-8") as f:
        f.write(f"# Watchlist results, {today}\n\n"
                f"{readable} of {len(companies)} company job lists read. "
                f"{len(results)} matching jobs in Germany, {len(top)} scoring 60 or more, "
                f"{len(new)} seen for the first time today.\n\n"
                "Open job boards:\n" + "\n".join(board_notes) + "\n\n"
                f"## New today\n\n{md_table(new) if new else 'Nothing new.'}\n\n"
                f"## Best matches (score 60+)\n\n{md_table(top) if top else 'None.'}\n\n"
                f"## Everything else\n\n{md_table([r for r in results if r['score'] < 60])}\n")
    with open(os.path.join(out, "health.md"), "w", encoding="utf-8") as f:
        f.write(f"# Which company job lists could be read, {today}\n\n"
                f"{readable} of {len(companies)} readable.\n\n"
                "| Company | City | Status | Career page | Jobs | In Germany | Matching |\n|---|---|---|---|---|---|---|\n")
        for h in sorted(health, key=lambda h: (not h[2].startswith("ok"), h[0].lower())):
            link = career_page(h[3], h[4])
            f.write(f"| {h[0]} | {h[1]} | {h[2]} | {link} | {h[5]} | {h[6]} | {h[7]} |\n")
    print(f"{readable}/{len(companies)} readable, {len(results)} matching jobs, {len(top)} top, {len(new)} new")


def read_one_page(url, use_browser):
    """python watch.py --page URL [--js] : read a single career page right now."""
    jobs = read_page(url, use_browser=use_browser)
    if jobs is None:
        print("Could not read that page (blocked by the site's robots.txt, or it did not answer).")
        return 1
    rows = [r for r in (assess(j, urllib.parse.urlsplit(url).netloc, "") for j in jobs) if r]
    rows.sort(key=lambda r: -r["score"])
    print(f"{len(jobs)} data/AI job links found, {len(rows)} in Germany and not senior or student-only.\n")
    print(md_table(rows) if rows else "No matching jobs.")
    others = [j for j in jobs if not j["location"]]
    if others:
        print("\nLinks with no German city next to them (check by hand):")
        for j in others[:40]:
            print(f"- {j['title']}: {j['url']}")
    return 0


if __name__ == "__main__":
    if "--page" in sys.argv:
        target = sys.argv[sys.argv.index("--page") + 1]
        sys.exit(read_one_page(target, "--js" in sys.argv))
    sys.exit(main())
