#!/usr/bin/env python3
"""
EzWorkers job import. Runs every 6 hours in GitHub Actions.

Reads Gulf jobs from the official career pages of the companies listed in
COMPANIES, using the public job feeds behind those pages, plus Adzuna.
Only jobs in the six GCC countries, posted in the last 45 days, are saved.
Applicants are always sent to the company's own page.

To add a company: find its name in the web address of its career page, e.g.
  careers.smartrecruiters.com/AccorHotel     -> ("smartrecruiters", "AccorHotel", "Accor")
  boards.greenhouse.io/careem                -> ("greenhouse", "careem", "Careem")
  jobs.ashbyhq.com/ziina                     -> ("ashby", "ziina", "Ziina")
  jobs.lever.co/binance                      -> ("lever", "binance", "Binance")
"""
import hashlib
import html
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

SB = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
DRY = "--dry-run" in sys.argv
LIVE_DAYS = 45
NOW = datetime.now(timezone.utc)
CUTOFF = NOW - timedelta(days=LIVE_DAYS)

COMPANIES = [
    ("smartrecruiters", "AccorHotel", "Accor"),
    ("smartrecruiters", "AECOM2", "AECOM"),
    ("smartrecruiters", "EgisGroup", "Egis"),
    ("smartrecruiters", "DeliveryHero", "Delivery Hero"),
    ("smartrecruiters", "Assystem", "Assystem"),
    ("smartrecruiters", "SGS", "SGS"),
    ("smartrecruiters", "Nagarro1", "Nagarro"),
    ("smartrecruiters", "Veolia", "Veolia"),
    ("smartrecruiters", "Devoteam", "Devoteam"),
    ("smartrecruiters", "BESIX", "BESIX"),
    ("smartrecruiters", "NMCHealthcare", "NMC Healthcare"),
    ("smartrecruiters", "TurnerTownsend", "Turner & Townsend"),
    ("smartrecruiters", "Sia", "Sia"),
    ("smartrecruiters", "BoschGroup", "Bosch"),
    ("smartrecruiters", "AFRY", "AFRY"),
    ("greenhouse", "lucidmotors", "Lucid Motors"),
    ("greenhouse", "tamara", "Tamara"),
    ("greenhouse", "careem", "Careem"),
    ("greenhouse", "deliveroo", "Deliveroo"),
    ("greenhouse", "bybit", "Bybit"),
    ("greenhouse", "binance", "Binance"),
    ("greenhouse", "scaleai", "Scale AI"),
    ("greenhouse", "datadog", "Datadog"),
    ("greenhouse", "purestorage", "Pure Storage"),
    ("greenhouse", "mongodb", "MongoDB"),
    ("greenhouse", "databricks", "Databricks"),
    ("greenhouse", "alixpartners", "AlixPartners"),
    ("greenhouse", "celonis", "Celonis"),
    ("ashby", "qlub", "Qlub"),
    ("ashby", "ziina", "Ziina"),
    ("ashby", "cohere", "Cohere"),
    ("ashby", "openai", "OpenAI"),
    ("ashby", "elevenlabs", "ElevenLabs"),
]

GCC = [
    ("Saudi Arabia", "sa", r"saudi|ksa|riyadh|jeddah|dammam|(al )?khobar|dhahran|jubail|yanbu|makkah|mecca|madinah|medina|neom|tabuk|al ?ula|abha|taif|hail|qassim|jazan"),
    ("UAE", "ae", r"uae|u\.a\.e\.?|united arab emirates|dubai|abu dhabi|sharjah|ajman|fujairah|ras al[ -]khaimah|al ain"),
    ("Qatar", "qa", r"qatar|doha|lusail"),
    ("Kuwait", "kw", r"kuwait"),
    ("Bahrain", "bh", r"bahrain|manama"),
    ("Oman", "om", r"oman|muscat|salalah|sohar|duqm"),
]
GCC = [(c, code, re.compile(r"(?<![a-z])(" + rx + r")(?![a-z])", re.I)) for c, code, rx in GCC]

# First match wins. Whole words only, so "with" is never read as "it".
SECTORS = [
    ("Procurement & Supply Chain", r"procurement|buyer|purchas\w+|sourcing|supply chain|logistics?|warehouse|storekeeper|inventory|materials? (manager|controller|coordinator)|category manager|freight|fulfil\w+|courier|rider|driver"),
    ("Healthcare", r"nurse|nursing|doctor|physician|clinical|medical|pharmac\w+|hospital|dentist|therapist|surgeon|radiograph\w+"),
    ("Hospitality & Retail", r"chef|cook|commis|kitchen|barista|waiter|waitress|bartender|restaurant|food (and|&) beverage|f&b|housekeep\w+|front (office|desk)|guest|concierge|bell\w*|butler|hotel|spa|lifeguard|banquet\w*|steward\w*|room attendant|reservations?|hostess|culinary|pastry|butcher|store manager|cashier|retail|demi chef|sous chef|recreation"),
    ("Oil & Gas / Energy", r"oil|gas|petroleum|drilling|refinery|petrochemical\w*|nuclear|energy|power plant|renewables?|solar"),
    ("Finance & Banking", r"financ\w+|account(ant|s|ing)|audit\w*|treasury|tax|payroll|bank\w*|credit|investment|compliance|risk|aml"),
    ("HR & Admin", r"hr|human resources|people (partner|operations)|recruit\w*|talent|admin\w*|secretary|receptionist|office manager|document controll?er|personal assistant|executive assistant"),
    ("Construction & Infrastructure", r"construction|site (engineer|manager|supervisor)|civil|structural|architect(ure|ural)?(?! data)|quantity survey\w+|surveyor|planning engineer|planner|project controls|resident engineer|building|infrastructure|rail\w*|metro|tunnel\w*|highway\w*|roads?|bridge|bim|landscape|urban|concrete|cost manager|commercial manager|contracts? (manager|engineer|administrator)"),
    ("IT & Technology", r"it|software|developer|devops|data|cloud|cyber\w*|security engineer|backend|frontend|full[ -]?stack|machine learning|ai|ml|sap|erp|network engineer|systems? administrator|product manager|ux|ui|qa engineer|android|ios|sre|solutions? (architect|engineer)"),
    ("Sales & Marketing", r"sales|marketing|business development|account (manager|executive|director)|brand|social media|content|partnerships?|growth|communications?|seo|commercial"),
    ("Engineering & Technical", r"engineer\w*|technician|mechanical|electrical|maintenance|mep|hvac|plumber|electrician|welder|commissioning|hse|safety|quality|inspector|manufacturing|production|cad|testing|laboratory"),
]
SECTORS = [(s, re.compile(r"(?<![a-z])(" + rx + r")(?![a-z])", re.I)) for s, rx in SECTORS]

# Used when the job title gives no clue
DEFAULT_SECTOR = {"Accor": "Hospitality & Retail", "AECOM": "Construction & Infrastructure", "Egis": "Construction & Infrastructure",
                  "BESIX": "Construction & Infrastructure", "NMC Healthcare": "Healthcare", "Lucid Motors": "Engineering & Technical"}

web = requests.Session()
web.headers["User-Agent"] = "EzWorkersBot/2.0 (+https://ezworkers.com)"


def get(url, **params):
    for wait in (2, 8, 0):
        try:
            r = web.get(url, params=params, timeout=30)
            if r.status_code == 429 and wait:
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        except requests.HTTPError:
            raise
        except requests.RequestException:
            if not wait:
                raise
            time.sleep(wait)


def country_of(*texts):
    for t in texts:
        for name, _, rx in GCC:
            if t and rx.search(t):
                return name
    return ""


def sector_of(title, extra=""):
    for t in (title, extra):
        for name, rx in SECTORS:
            if t and rx.search(t):
                return name
    return "General"


def plain(s, limit=6000):
    """HTML to clean text with line breaks. The site shows one paragraph per line."""
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n- ", s)
    s = re.sub(r"(?i)<br\s*/?>|</?(p|div|ul|ol|h[1-6]|tr|section)[^>]*>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s).replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in s.split("\n")]
    return re.sub(r"\n-\s*\n+", "\n- ", "\n".join(x for x in lines if x))[:limit]


def job_type(t):
    t = (t or "").lower()
    if "part" in t:
        return "Part-time"
    if "contract" in t or "temp" in t or "fixed" in t:
        return "Contract"
    return "Full-time"


def when(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def make(source, uid, title, company, location, country, url, posted, kind="", extra="", desc="", detail=None):
    return {"key": hashlib.sha256(f"{source}:{uid}".encode()).hexdigest()[:32], "title": (title or "").strip()[:200],
            "company": company, "location": (location or "").strip()[:200], "country": country, "url": url,
            "posted": posted, "type": job_type(kind), "extra": extra, "desc": desc, "detail": detail}


# ── Official company feeds ───────────────────────────────────────────

def smartrecruiters(slug, company):
    base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    for name, code, _ in GCC:
        offset = 0
        while True:
            d = get(base, country=code, limit=100, offset=offset)
            for j in d.get("content", []):
                loc = j.get("location") or {}
                dep = (j.get("department") or {}).get("label", "")
                yield make("smartrecruiters", j["id"], j["name"], company, loc.get("city"), name,
                           f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", when(j.get("releasedDate")),
                           (j.get("typeOfEmployment") or {}).get("label", ""),
                           dep + " " + (j.get("function") or {}).get("label", ""),
                           detail=lambda i=j["id"]: sr_text(base, i))
            offset += 100
            if offset >= d.get("totalFound", 0):
                break


def sr_text(base, job_id):
    parts = (get(f"{base}/{job_id}").get("jobAd") or {}).get("sections") or {}
    return "\n".join(plain((parts.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications", "additionalInformation"))


def greenhouse(slug, company):
    for j in get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", content="true")["jobs"]:
        loc = (j.get("location") or {}).get("name", "")
        c = country_of(loc)
        if c:
            yield make("greenhouse", f"{slug}:{j['id']}", j["title"], company, loc, c, j["absolute_url"],
                       when(j.get("first_published") or j.get("updated_at")), "",
                       " ".join(d.get("name", "") for d in j.get("departments") or []), plain(j.get("content")))


def ashby(slug, company):
    for j in get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")["jobs"]:
        places = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        loc = next((p for p in places if country_of(p)), "")
        if loc and j.get("isListed", True):
            yield make("ashby", j["id"], j["title"], company, loc, country_of(loc), j["jobUrl"], when(j.get("publishedAt")),
                       j.get("employmentType"), j.get("department") or "", plain(j.get("descriptionHtml")))


def lever(slug, company):
    for j in get(f"https://api.lever.co/v0/postings/{slug}", mode="json"):
        cat = j.get("categories") or {}
        places = [cat.get("location") or ""] + (cat.get("allLocations") or [])
        loc = next((p for p in places if country_of(p)), "")
        if loc:
            yield make("lever", j["id"], j["text"], company, loc, country_of(loc), j["hostedUrl"],
                       datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc), cat.get("commitment"), cat.get("team") or "",
                       plain(j.get("description")) + "\n" + "\n".join(x["text"] + "\n" + plain(x["content"]) for x in j.get("lists") or []))


# ── Adzuna: Gulf jobs advertised by recruiters abroad ────────────────

def adzuna():
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        return
    for where in ("saudi arabia", "riyadh", "dubai", "abu dhabi", "qatar", "kuwait", "bahrain", "oman"):
        try:
            d = get("https://api.adzuna.com/v1/api/jobs/gb/search/1", app_id=app_id, app_key=app_key,
                    title_only=where, results_per_page=50, sort_by="date")
        except Exception as e:
            print(f"  Adzuna {where}: {type(e).__name__}")
            continue
        for j in d.get("results", []):
            c = country_of(plain(j.get("title")))
            if c:
                company = (j.get("company") or {}).get("display_name") or "Confidential"
                title = plain(j["title"], 200)
                # The link changes on every search, so repeats are found by title and company.
                yield make("adzuna", f"{title}|{company}".lower(), title, company, "", c, j["redirect_url"], when(j.get("created")),
                           j.get("contract_type"), (j.get("category") or {}).get("label", ""), plain(j.get("description")))


# ── Database ─────────────────────────────────────────────────────────

def db(method, path, **kw):
    headers = {"apikey": KEY, "Content-Type": "application/json", **kw.pop("headers", {})}
    if KEY.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + KEY
    r = requests.request(method, SB + "/rest/v1" + path, headers=headers, timeout=60, **kw)
    if not r.ok:
        raise RuntimeError(f"database {r.status_code}: {r.text[:200]}")
    return r


def saved(keys):
    out = set()
    for i in range(0, len(keys), 100):
        out |= {x["url_hash"] for x in db("GET", f"/jobs?select=url_hash&url_hash=in.({','.join(keys[i:i + 100])})").json()}
    return out


def close_removed(source_ok, open_keys):
    """Close official jobs that the company has taken down."""
    rows, offset = [], 0
    while True:
        page = db("GET", f"/jobs?select=id,url_hash,company&source=eq.official&is_active=eq.true&posted_at=gte.{CUTOFF:%Y-%m-%dT%H:%M:%SZ}&order=id&limit=1000&offset={offset}").json()
        rows += page
        offset += 1000
        if len(page) < 1000:
            break
    gone = [r["id"] for r in rows if r["company"] in source_ok and r["url_hash"] not in open_keys]
    for i in range(0, len(gone), 100):
        db("PATCH", f"/jobs?id=in.({','.join(gone[i:i + 100])})", json={"is_active": False})
    print(f"Closed {len(gone)} jobs that companies removed")


def main():
    readers = {"smartrecruiters": smartrecruiters, "greenhouse": greenhouse, "ashby": ashby, "lever": lever}
    found, open_keys, source_ok = {}, set(), set()
    for kind, slug, company in COMPANIES:
        try:
            jobs = list(readers[kind](slug, company))
        except Exception as e:
            print(f"  {company}: could not read ({type(e).__name__})")
            continue
        open_keys |= {j["key"] for j in jobs}
        if jobs:
            source_ok.add(company)
        fresh = [j for j in jobs if j["title"] and j["posted"] and CUTOFF < j["posted"] <= NOW + timedelta(days=1)]
        found.update({j["key"]: {**j, "source": "official"} for j in fresh})
        print(f"  {company}: {len(jobs)} in the Gulf, {len(fresh)} under {LIVE_DAYS} days old")
    try:
        for j in adzuna():
            if j["posted"] and j["posted"] > CUTOFF:
                found.setdefault(j["key"], {**j, "source": "adzuna"})
    except Exception as e:
        print(f"  Adzuna: {type(e).__name__}")

    have = set() if DRY else saved(list(found))
    new = [j for j in found.values() if j["key"] not in have]
    print(f"\n{len(found)} Gulf jobs found, {len(new)} are new")

    rows = []
    for j in new:
        if j["detail"] and not (DRY and len(rows) >= 40):
            try:
                j["desc"] = j["detail"]()
                time.sleep(0.1)
            except Exception:
                continue  # tried again in 6 hours
        rows.append({"title": j["title"], "company": j["company"], "location": j["location"], "country": j["country"],
                     "sector": sector_of(j["title"], j["extra"]) if j["company"] not in DEFAULT_SECTOR else
                     (sector_of(j["title"]).replace("General", DEFAULT_SECTOR[j["company"]])), "job_type": j["type"], "salary": "", "description": j["desc"][:6000],
                     "apply_url": j["url"], "source": j["source"], "url_hash": j["key"], "is_active": True,
                     "posted_at": min(j["posted"], NOW).isoformat()})
        if len(rows) % 100 == 0 and not DRY:
            save(rows[-100:])
    if DRY:
        return rows
    if len(rows) % 100:
        save(rows[-(len(rows) % 100):])
    print(f"Saved {len(rows)} new jobs")
    close_removed(source_ok, open_keys)


def save(rows):
    db("POST", "/jobs?on_conflict=url_hash", json=rows, headers={"Prefer": "resolution=ignore-duplicates,return=minimal"})


if __name__ == "__main__":
    main()
