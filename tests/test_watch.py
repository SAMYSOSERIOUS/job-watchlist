"""Offline tests: feed the readers sample payloads shaped like the real ones."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import watch

watch.TODAY = dt.date(2026, 12, 4)

EN_DESC = ("We are looking for a curious person to join our team. You will work with the "
           "data team and our engineers. You have experience with Python and SQL and you "
           "are fluent in English. German is a plus but not required. Up to 2 years of "
           "experience, internships count. ") * 2
DE_DESC = ("Wir suchen dich für unser Team. Du arbeitest mit den Daten und der Technik und "
           "bringst sehr gute Deutschkenntnisse sowie Kenntnisse in Python mit. Wir bieten "
           "dir eine tolle Kultur und flexible Zeiten bei uns in Hamburg oder Berlin. ") * 2

FAKE = {
    "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true": json.dumps({"jobs": [
        {"title": "Junior Applied Scientist", "location": {"name": "Leipzig, Germany"},
         "absolute_url": "https://x/1", "first_published": "2026-12-03T10:00:00-05:00",
         "content": "&lt;p&gt;" + EN_DESC + "&lt;/p&gt;"},
        {"title": "Senior Data Scientist", "location": {"name": "Berlin, Germany"},
         "absolute_url": "https://x/2", "updated_at": "2026-12-01T10:00:00-05:00", "content": EN_DESC},
        {"title": "Data Analyst", "location": {"name": "London, UK"},
         "absolute_url": "https://x/3", "updated_at": "2026-12-01T10:00:00-05:00", "content": EN_DESC},
        {"title": "Account Executive, Data Cloud", "location": {"name": "Berlin"},
         "absolute_url": "https://x/4", "updated_at": "2026-12-01", "content": EN_DESC},
        {"title": "Working Student Data Science", "location": {"name": "Berlin"},
         "absolute_url": "https://x/5", "updated_at": "2026-12-01", "content": EN_DESC},
        {"title": "(Senior) Data Analyst (m/f/d)", "location": {"name": "Hamburg, Germany"},
         "absolute_url": "https://x/6", "updated_at": "2026-09-04", "content": EN_DESC},
    ]}),
    "https://api.eu.lever.co/v0/postings/beta?mode=json": json.dumps([
        {"text": "Datenanalyst (m/w/d)", "categories": {"location": "Hamburg"},
         "hostedUrl": "https://y/1", "createdAt": 1796040000000, "descriptionPlain": DE_DESC,
         "lists": [{"content": "<li>3+ Jahre Erfahrung</li>"}]},
    ]),
    "https://api.ashbyhq.com/posting-api/job-board/gamma": json.dumps({"jobs": [
        {"title": "AI Engineer", "location": "Remote", "isListed": True,
         "secondaryLocations": [{"location": "Heidelberg"}], "publishedAt": "2026-11-20T15:11:10.060+00:00",
         "jobUrl": "https://z/1", "descriptionPlain": EN_DESC + " You have 5+ years of experience."},
        {"title": "Hidden Data Role", "location": "Berlin", "isListed": False, "jobUrl": "https://z/2"},
    ]}),
    "https://delta.jobs.personio.de/xml?language=en":
        "<?xml version='1.0'?><workzag-jobs><position><id>7</id><office>Berlin (Hybrid)</office>"
        "<name>Data Scientist (f/m/d)</name><createdAt>2026-08-14T14:14:08+00:00</createdAt>"
        "<jobDescriptions><jobDescription><name>Tasks</name><value><![CDATA[<p>" + EN_DESC +
        "</p>]]></value></jobDescription></jobDescriptions></position></workzag-jobs>",
    "https://apply.workable.com/api/v1/widget/accounts/eps?details=true": json.dumps({"jobs": [
        {"title": "Data & AI Engineer (Frankfurt or Munich, Germany)", "city": "Frankfurt",
         "country": "Germany", "url": "https://w/1", "published_on": "2026-11-24",
         "description": "<p>" + EN_DESC + " 2 to 4 years of experience building software.</p>"}]}),
}


PAGE = """<html><body>
<a href="/en/jobs/1-Junior-Applied-Scientist">Junior Applied Scientist (all genders)</a><span>Berlin</span>
<a href="/en/jobs/2-Senior-Applied-Scientist">Senior Applied Scientist</a><span>Zurich</span>
<a href="/en/jobs/3-Data-Analyst">Data Analyst - Fashion</a><div>Zurich</div>
<a href="/en/about">About our data culture and how we work together here</a>
<a href="/en/jobs/4">Verkäufer (all genders)</a><span>Berlin</span></body></html>"""
FAKE["https://jobs.shop.example/en/jobs?search=data"] = PAGE
FAKE["https://jobs.shop.example/robots.txt"] = "User-agent: *\nDisallow: /private/"
FAKE["https://jobs.shop.example/en/jobs/1-Junior-Applied-Scientist"] = "<html><p>" + EN_DESC + "</p></html>"
FAKE["https://blocked.example/robots.txt"] = "User-agent: *\nDisallow: /"
FAKE["https://blocked.example/jobs"] = PAGE
WD = json.dumps({"jobPostings": [
    {"title": "Data Scientist", "externalPath": "/job/Heidelberg/Data-Scientist_JR1", "locationsText": "Heidelberg", "postedOn": "Posted 3 Days Ago"},
    {"title": "Postdoctoral Fellow", "externalPath": "/job/x", "locationsText": "Hamburg", "postedOn": "Posted 30+ Days Ago"}]})


FAKE["https://www.arbeitnow.com/api/job-board-api?page=1"] = json.dumps({"data": [
    {"company_name": "Tiny GmbH", "title": "Junior Data Analyst", "location": "Leipzig", "remote": False,
     "url": "https://an/1", "created_at": 1796040000, "description": "<p>" + EN_DESC + "</p>", "tags": ["english"]},
    {"company_name": "Paris SAS", "title": "Data Analyst", "location": "Paris", "remote": False,
     "url": "https://an/2", "created_at": 1796040000, "description": EN_DESC, "tags": []}],
    "links": {"next": None}})
BA = json.dumps({"stellenangebote": [
    {"titel": "Data Scientist (m/w/d)", "refnr": "10000-1-S", "arbeitgeber": "Mittelstand AG",
     "arbeitsort": {"ort": "Ulm", "region": "Baden-Württemberg"}, "aktuelleVeroeffentlichungsdatum": "2026-12-02"}]})


def fake_fetch(url, data=None, headers=None):
    if url.startswith("https://rest.arbeitsagentur.de/") and (headers or {}).get("X-API-Key"):
        return 200, BA
    if url == "https://lab.wd103.myworkdayjobs.com/wday/cxs/lab/LAB/jobs" and data:
        return 200, WD
    return (200, FAKE[url]) if url in FAKE else (404, "")


watch.fetch = fake_fetch


def rows(reader, slug, name="X"):
    jobs = reader(slug)
    assert jobs is not None, "reader did not recognise the payload"
    return [r for r in (watch.assess(j, name, "Berlin") for j in jobs) if r]


def test_greenhouse_filters():
    got = rows(watch.read_greenhouse, "acme")
    titles = [r["title"] for r in got]
    assert titles == ["Junior Applied Scientist", "(Senior) Data Analyst (m/f/d)"], titles
    top = got[0]
    assert top["posted"] == "2026-12-03" and top["age_days"] == 1
    assert top["language"] == "en" and top["german"] == "optional" and top["years"] == 2
    assert "junior title" in top["flags"] and "outside Berlin/Munich" in top["flags"]
    assert top["score"] > got[1]["score"]
    assert "old posting" in got[1]["flags"]


def test_lever_german_ad_penalised():
    got = rows(watch.read_lever, "beta")
    assert len(got) == 1
    r = got[0]
    assert r["language"] == "de" and r["german"] == "required" and r["years"] == 3
    assert r["score"] < 30, r["score"]
    assert r["posted"] == "2026-11-30"


def test_ashby_secondary_location_and_unlisted():
    got = rows(watch.read_ashby, "gamma")
    assert [r["title"] for r in got] == ["AI Engineer"]
    assert "Heidelberg" in got[0]["location"] and got[0]["years"] == 5
    assert "asks 5+ years" in got[0]["flags"]


def test_personio_and_workable():
    p = rows(watch.read_personio, "delta")
    assert p and p[0]["url"].endswith("/job/7?language=en") and p[0]["posted"] == "2026-08-14"
    w = rows(watch.read_workable, "eps")
    assert w and w[0]["years"] == 2 and "asks 2 years" in w[0]["flags"]  # lower end of "2 to 4 years"


def test_unknown_company_is_not_found():
    name, info, jobs = watch.read_company({"name": "Nobody GmbH", "city": "Ulm", "ats": "", "slug": "nobody"}, {})
    assert jobs is None and info["status"] == "not found" and info["not_found"] == "2026-12-04"


def test_autodetect_finds_the_right_system():
    name, info, jobs = watch.read_company({"name": "Gamma", "city": "Berlin", "ats": "", "slug": "gamma"}, {})
    assert info["ats"] == "ashby" and info["slug"] == "gamma" and len(jobs) == 1


def test_saved_company_survives_a_one_day_outage():
    saved = {"Acme": {"ats": "greenhouse", "slug": "gone"}}
    name, info, jobs = watch.read_company({"name": "Acme", "city": "Berlin", "ats": "", "slug": "gone"}, saved)
    assert jobs is None and info["status"] == "unreadable today" and info["ats"] == "greenhouse"


def test_plain_career_page():
    jobs = watch.read_page("https://jobs.shop.example/en/jobs?search=data")
    assert [j["title"] for j in jobs] == ["Junior Applied Scientist (all genders)", "Senior Applied Scientist",
                                           "Data Analyst - Fashion", "About our data culture and how we work together here"]
    kept = [r for r in (watch.assess(j, "Shop", "Berlin") for j in jobs) if r]
    assert [r["title"] for r in kept] == ["Junior Applied Scientist (all genders)"], kept
    assert kept[0]["url"] == "https://jobs.shop.example/en/jobs/1-Junior-Applied-Scientist"
    assert kept[0]["language"] == "en" and kept[0]["german"] == "optional"


def test_robots_block_is_respected():
    assert watch.read_page("https://blocked.example/jobs") is None


def test_workday():
    jobs = watch.read_workday("lab|wd103|LAB")
    assert len(jobs) == 2 and jobs[0]["posted"] == "2026-12-01"
    assert jobs[0]["url"] == "https://lab.wd103.myworkdayjobs.com/en-US/LAB/job/Heidelberg/Data-Scientist_JR1"
    kept = [r for r in (watch.assess(j, "Lab", "Heidelberg") for j in jobs) if r]
    assert [r["title"] for r in kept] == ["Data Scientist"]
    assert watch.career_page("workday", "lab|wd103|LAB") == "https://lab.wd103.myworkdayjobs.com/LAB"


def test_open_boards():
    pairs, note = watch.board_arbeitnow()
    kept = [(c, watch.assess(j, c, "")) for c, j in pairs]
    kept = [(c, r) for c, r in kept if r]
    assert [(c, r["title"], r["posted"]) for c, r in kept] == [("Tiny GmbH", "Junior Data Analyst", "2026-11-30")]
    pairs, note = watch.board_arbeitsagentur()
    assert len(pairs) == 1 and pairs[0][0] == "Mittelstand AG"   # same ad from 8 searches counted once
    r = watch.assess(pairs[0][1], "Mittelstand AG", "")
    assert r and r["url"].endswith("/jobdetail/10000-1-S") and r["language"] == "de"


def test_german_sentence_logic():
    assert watch.german_needed("Fluent German is required.") == "required"
    assert watch.german_needed("German is a plus.") == "optional"
    assert watch.german_needed("We are a German company based in Berlin.") == ""
    assert watch.german_needed("Fluent English. German is nice to have.") == "optional"


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v(); print("ok", k)
