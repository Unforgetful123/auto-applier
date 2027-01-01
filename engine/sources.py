import hashlib
import html
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import requests
from bs4 import BeautifulSoup

BOARDS = {
    "wellfound": "Wellfound",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
}
PORTALS = {
    "linkedin": "linkedin.com",
    "indeed": "indeed.com",
    "cutshort": "cutshort.io",
    "jobgether": "jobgether.com",
    "glassdoor": "glassdoor.com",
}
KINDS = {
    **BOARDS,
    **dict(zip(PORTALS, ["LinkedIn", "Indeed", "Cutshort", "Jobgether", "Glassdoor"])),
    "other": "Other / manual",
}
HOSTS = {
    "greenhouse": ("boards.greenhouse.io", "job-boards.greenhouse.io"),
    "ashby": ("jobs.ashbyhq.com",),
    "lever": ("jobs.lever.co",),
}
WF = "https://wellfound.com"


class SourceError(Exception):
    pass


def safe(url):
    try:
        p = urlsplit(url)
        return bool(
            len(url) <= 2000
            and p.scheme == "https"
            and p.hostname
            and p.username is None
            and not p.password
            and p.port in (None, 443)
            and not re.search(r"[\s\\\x00-\x1f]", url)
        )
    except ValueError:
        return False


def belongs(url, domain):
    return safe(url) and (
        urlsplit(url).hostname == domain
        or urlsplit(url).hostname.endswith("." + domain)
    )


def site_url(kind, url):
    if not safe(url) or kind not in KINDS:
        raise ValueError("Enter a valid HTTPS web address.")
    p = urlsplit(url)
    if kind == "wellfound":
        if p.netloc != "wellfound.com" or not re.fullmatch(
            r"/(?:role|location|role-location|jobs)/[a-zA-Z0-9/-]+", p.path
        ):
            raise ValueError(
                "Use a public Wellfound listing page, for example https://wellfound.com/role/l/react-developer/india"
            )
        return WF + p.path.rstrip("/")
    if kind in HOSTS:
        if p.netloc not in HOSTS[kind] or not re.fullmatch("/[a-zA-Z0-9_-]+/?", p.path):
            raise ValueError(
                "Use the company board URL, for example https://"
                + HOSTS[kind][-1]
                + "/company"
            )
        return "https://" + p.netloc + p.path.rstrip("/")
    if kind in PORTALS and not belongs(url, PORTALS[kind]):
        raise ValueError("Use a link from " + PORTALS[kind])
    return url


def job_id(url):
    p = urlsplit(url)
    host = p.hostname.removeprefix("www.")
    key = host + p.path.rstrip("/")
    if host == "wellfound.com" and (m := re.match("/jobs/([0-9]+)", p.path)):
        key = "wf/" + m[1]
    elif belongs(url, "indeed.com") and "jk" in parse_qs(p.query):
        key = "indeed/" + parse_qs(p.query)["jk"][0]
    elif belongs(url, "linkedin.com") and (
        m := re.search(r"/jobs/view/(?:[^/]*-)?(\d+)", p.path)
    ):
        key = "li/" + m[1]
    elif p.query:
        keep = {
            k: v
            for k, v in parse_qs(p.query).items()
            if not k.lower().startswith(("utm_", "tracking", "refid", "trk", "gh_src"))
        }
        key += "?" + urlencode(sorted(keep.items()), doseq=True) if keep else ""
    return hashlib.sha256(key.encode()).hexdigest()


def get(url):
    try:
        r = requests.get(
            url,
            timeout=(12, 12),
            allow_redirects=False,
            headers={"User-Agent": "AutoApplier/2.0 (personal job search)"},
        )
    except requests.Timeout:
        raise SourceError("Source timed out. Try again later.")
    except requests.RequestException:
        raise SourceError("Network or TLS connection failed. Check source access.")
    if r.status_code != 200:
        raise SourceError(
            f"Source returned HTTP {r.status_code}. Check the URL or open it manually."
        )
    return r


def plain(s):
    return BeautifulSoup(html.unescape(s or ""), "html.parser").get_text(
        " ", strip=True
    )[:16000]


def wellfound(markup):
    root = BeautifulSoup(markup, "html.parser")
    result = {}
    for a in root.select('a[href^="/jobs/"]'):
        path = a["href"].split("?")[0]
        if not re.fullmatch(r"/jobs/\d+[-\w]*", path) or not a.get_text(strip=True):
            continue
        row = a.parent.parent
        group = next(
            (x for x in list(a.parents)[:7] if x.select_one('a[href^="/company/"]')),
            None,
        )
        company = (
            next(
                (
                    x.get_text(" ", strip=True)
                    for x in group.select('a[href^="/company/"]')
                    if x.get_text(strip=True)
                ),
                "Unknown",
            )
            if group
            else "Unknown"
        )
        meta = row.get_text(" ", strip=True)
        loc = next(
            (
                x.get_text(" ", strip=True)
                for x in row.select("div")
                if re.match(
                    "(?i)^(Remote|In office|Onsite|Hybrid)", x.get_text(" ", strip=True)
                )
            ),
            "",
        )
        exp = re.search(r"(\d+) years? of exp", meta)
        result[path] = dict(
            title=a.get_text(" ", strip=True),
            company=company,
            location=loc,
            description=meta,
            url=WF + path,
            years=int(exp[1]) if exp else None,
            type="Full time" if "Full-time" in meta else "",
        )
    if not result:
        raise SourceError(
            "No readable listing cards. Check the page for sign-in, verification or a layout change."
        )
    return list(result.values())[:40]


def detail(j, markup):
    expected = re.match(r"https://wellfound\.com/jobs/(\d+)", j["url"])[1]
    for el in BeautifulSoup(markup, "html.parser").select(
        'script[type="application/ld+json"]'
    ):
        try:
            d = json.loads(el.get_text())
        except ValueError:
            continue
        if (
            not isinstance(d, dict)
            or d.get("@type") != "JobPosting"
            or str((d.get("identifier") or {}).get("value")) != expected
        ):
            continue
        salary = d.get("baseSalary") or {}
        v = salary.get("value") or {}
        if (
            not isinstance(v, dict)
            or salary.get("currency") != "INR"
            or v.get("unitText") != "YEAR"
        ):
            v = {}
        region = d.get("applicantLocationRequirements") or []
        if isinstance(region, dict):
            region = [region]
        remote = ", ".join(
            x["name"] for x in region if isinstance(x, dict) and x.get("name")
        )
        loc = j["location"]
        if d.get("jobLocationType") == "TELECOMMUTE" and remote:
            loc = "Remote · " + remote
        experience = d.get("experienceRequirements")
        if isinstance(experience, str) and experience.strip().lower() == "no requirements":
            months = 0
        elif isinstance(experience, dict) or not experience:
            months = (experience or {}).get("monthsOfExperience")
        else:
            return dict(j, verified=False)
        return dict(
            j,
            title=d["title"],
            company=d["hiringOrganization"]["name"],
            location=loc,
            years=(int(months) + 11) // 12 if months is not None else j.get("years"),
            posted=d.get("datePosted", ""),
            type=str(d.get("employmentType") or ""),
            description=plain(d.get("description")),
            min_inr=v.get("minValue"),
            max_inr=v.get("maxValue"),
            verified=d.get("directApply") is True,
        )
    return j


def listings(site):
    url = site_url(site.kind, site.url)
    if site.kind == "wellfound":
        return wellfound(get(url).content)
    slug = urlsplit(url).path.strip("/")
    if site.kind == "greenhouse":
        rows = get(
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        ).json()["jobs"]
        return [
            dict(
                title=i["title"],
                company=i.get("company_name") or site.name,
                location=(i.get("location") or {}).get("name", ""),
                description=plain(i.get("content")),
                url=i["absolute_url"],
            )
            for i in rows[:350]
        ]
    if site.kind == "lever":
        rows = get(f"https://api.lever.co/v0/postings/{slug}?mode=json").json()
        return [
            dict(
                title=i["text"],
                company=site.name,
                location=(i.get("workplaceType") or "")
                + " "
                + (i["categories"].get("location") or ""),
                type=i["categories"].get("commitment", ""),
                description=(
                    (i.get("descriptionPlain") or "")
                    + " "
                    + plain(" ".join(x.get("content", "") for x in i.get("lists", [])))
                )[:16000],
                url=i["hostedUrl"],
            )
            for i in rows[:350]
        ]
    if site.kind == "ashby":
        rows = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").json()[
            "jobs"
        ]
        return [
            dict(
                title=i["title"],
                company=site.name,
                location=("Remote · " if i.get("isRemote") else "") + i["location"],
                type=i.get("employmentType", ""),
                description=(i.get("descriptionPlain") or "")[:16000],
                url=i["jobUrl"],
            )
            for i in rows[:350]
            if i.get("isListed", True)
        ]
    return []
