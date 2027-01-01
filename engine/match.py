"""Transparent matching with conservative rules for unattended submissions."""

import io
import re
import zipfile
from datetime import datetime, timedelta, timezone

from database import Resume, lock

SKILLS = """React|React Native|JavaScript|TypeScript|Node.js|Express|Next.js|Redux|Angular|Vue|Svelte|Django|Python|Flask|FastAPI|PostgreSQL|SQL|MySQL|MongoDB|Redis|Firebase|Supabase|PocketBase|Git|GitHub|Docker|Kubernetes|AWS|Azure|HTML|CSS|Tailwind|GraphQL|REST|Expo|Android|iOS|Java|Spring|Kotlin|Swift|C++|C#|.NET|PHP|Laravel|Ruby|Go|Rust|Linux|Windows Server|PowerShell|Networking|Intune|Active Directory|Entra ID|Microsoft 365|Excel|Power BI|Tableau|Figma|Jira|Selenium|Playwright|WordPress|Flutter|Machine Learning|Pandas|Communication|Sales|Accounting|Marketing|Customer Support|Technical Support|IT Support|Troubleshooting|DevOps|CI/CD|WebRTC""".split(
    "|"
)


def norm(s):
    s = re.sub(r"(?i)\b(react|node|next|vue|express|angular)\.?\s*js\b", r"\1", s)
    s = re.sub(r"(?i)\b(front|back)[ -]?end\b", r"\1end", s)
    s = re.sub(r"(?i)\bfull[ -]?stack\b", "fullstack", s)
    return " ".join(re.findall(r"[a-z0-9+#]+", s.lower()))


def contains(text, word):
    return bool(norm(word)) and " " + norm(word) + " " in " " + norm(text) + " "


def parts(s):
    return [i.strip() for i in s.split(",") if norm(i)]


def skills(text):
    words = " " + norm(text) + " "
    return [s for s in SKILLS if " " + norm(s) + " " in words]


def parse_resume(name, raw, extra=""):
    if len(raw) > 3_000_000 or not raw:
        raise ValueError("Choose a file up to 3 MB.")
    buf = io.BytesIO(raw)
    if name.lower().endswith(".pdf"):
        from pypdf import PdfReader

        if b"%PDF-" not in raw[:1024]:
            raise ValueError()
        pdf = PdfReader(buf)
        if len(pdf.pages) > 25:
            raise ValueError()
        text = " ".join(p.extract_text() or "" for p in pdf.pages)
    elif name.lower().endswith(".docx"):
        import docx

        with zipfile.ZipFile(buf) as z:
            if sum(i.file_size for i in z.infolist()) > 20_000_000:
                raise ValueError()
        doc = docx.Document(buf)
        text = " ".join(
            [p.text for p in doc.paragraphs]
            + [c.text for t in doc.tables for r in t.rows for c in r.cells]
        )
    else:
        raise ValueError()
    if len(text.strip()) < 30:
        raise ValueError()
    return Resume(
        name=name[:200],
        blob=lock(raw),
        skills=list(dict.fromkeys(skills(text) + parts(extra)))[:100],
    )


def assess(j, res, p):
    title = j["title"]
    location = j.get("location", "")
    desc = j.get("description", "")
    jobtype = j.get("type", "").lower().replace("_", " ").replace("-", " ")
    loc = norm(location)
    remote = contains(loc, "remote") and any(contains(loc, x) for x in parts(p.remote))
    local = any(contains(loc, x) for x in parts(p.locations))
    role = any(contains(title, x) for x in parts(p.roles))
    overlap = [k for k in res.skills if contains(title + " " + desc, k)]
    blocked = next(
        (
            x
            for x in parts(p.exclude)
            if contains(title, x) or contains(j["company"], x)
        ),
        None,
    )
    years = j.get("years")
    req = re.findall(
        r"(?i)\b(\d{1,2})(?:\s*[-–]\s*\d+)?\+?\s*(?:years?|yrs?)\b(?:\s+of)?\s+(?:relevant |professional |work )?(?:experience|exp)\b",
        desc,
    )
    if req:
        years = max([int(x) for x in req] + [years or 0])
    score = (
        (35 if role else 0)
        + (25 if remote else 20 if local else 0)
        + min(40, len(overlap) * 10)
    )
    reasons = []
    if blocked:
        reasons.append("Excluded term " + blocked)
    if not role:
        reasons.append("Outside target roles")
    if years is not None and years > p.years:
        reasons.append(f"Requires {years} years")
    if any(
        x in jobtype + " " + norm(title)
        for x in ("intern", "contract", "part time", "temporary", "freelance")
    ):
        reasons.append("Outside full-time preference")
    if p.floor and j.get("max_inr") and j["max_inr"] < p.floor:
        reasons.append("Below salary floor")
    if location and not (remote or local) and "remote" not in loc:
        reasons.append("Outside preferred locations")
    if reasons:
        return score, "skipped", " · ".join(reasons)
    hold = []
    if not (remote or local):
        hold.append("Check location eligibility")
    if not overlap or score < p.cutoff:
        hold.append("Below match threshold")
    if p.floor and (j.get("min_inr") or 0) < p.floor:
        hold.append("Check salary")
    if "full time" not in jobtype and "fulltime" not in jobtype:
        hold.append("Check employment type")
    if not j.get("verified"):
        hold.append("Review listing")
    if not j.get("company") or j["company"] == "Unknown":
        hold.append("Check employer")
    if j.get("verified"):
        try:
            posted = datetime.fromisoformat(j["posted"].replace("Z", "+00:00"))
            if (
                not timedelta(0)
                <= datetime.now(timezone.utc) - posted
                <= timedelta(days=45)
            ):
                hold.append("Check posting date")
        except (KeyError, ValueError, TypeError):
            hold.append("Check posting date")
    reason = ", ".join(hold) or "Meets saved preferences"
    if overlap:
        reason += " · " + ", ".join(overlap[:8])
    return score, "review" if hold else "ready", reason
