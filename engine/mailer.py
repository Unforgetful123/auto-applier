import email
import imaplib
import re
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage
from email.policy import default

from bs4 import BeautifulSoup

from database import Job, now, unlock
from engine.sources import PORTALS, belongs


def links(markup, kind):
    domain = PORTALS[kind]
    patterns = {
        "linkedin": r"/jobs/view/",
        "indeed": r"/(?:viewjob|rc/clk|pagead/clk|m/viewjob|jobs\?jk=)",
        "cutshort": r"/job/",
        "jobgether": r"/offer/",
        "glassdoor": r"/job-listing/|/partner/jobListing",
    }
    for a in BeautifulSoup(markup, "html.parser").select("a[href]"):
        url = a["href"]
        title = " ".join(a.get_text(" ", strip=True).split())
        if (
            belongs(url, domain)
            and re.search(patterns[kind], url, re.I)
            and 4 <= len(title) <= 180
            and title.lower() not in ("apply now", "view job", "apply", "see job")
        ):
            yield dict(
                title=title,
                company="Unknown",
                url=url,
                location="",
                description="Imported from job alert",
            )


def inbox(p, sites):
    if not p.email or not p.mailkey:
        raise ValueError()
    result = {s.id: [] for s in sites}
    with imaplib.IMAP4_SSL("imap.gmail.com", timeout=12) as im:
        im.login(p.email, unlock(p.mailkey).decode())
        if im.select("AutoApplier", readonly=True)[0] != "OK":
            raise ValueError()
        status, ids = im.search(None, "ALL")
        if status != "OK":
            raise ValueError()
        for uid in ids[0].split()[-12:]:
            status, data = im.fetch(uid, "(BODY.PEEK[]<0.750000>)")
            if status != "OK" or not isinstance(data[0], tuple):
                continue
            msg = email.message_from_bytes(data[0][1], policy=default)
            for item in msg.walk():
                if (
                    item.get_content_type() != "text/html"
                    or item.get_content_disposition() == "attachment"
                ):
                    continue
                for s in sites:
                    result[s.id].extend(links(item.get_content(), s.kind))
    return result


def report(p, test=False):
    if not p.email or not p.mailkey:
        raise ValueError("Save Gmail settings first.")
    day = now().date()
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    jobs = (
        Job.query.filter(Job.changed >= start, Job.changed < start + timedelta(days=1))
        .order_by(Job.changed.desc())
        .all()
    )
    body = [f"Auto-Applier • {day} IST", p.scan_status, ""]
    for status, title in [
        ("applied", "Confirmed by site"),
        ("manual", "Marked applied by you"),
        ("uncertain", "Verify before retrying"),
        ("review", "Needs review"),
        ("ready", "Ready"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    ]:
        rows = [j for j in jobs if j.status == status]
        body.append(f"{title} ({len(rows)})")
        for j in rows[:30]:
            body.extend(
                [
                    f"{j.title} — {j.company} · {j.source} · {j.score}%",
                    j.reference or j.reason,
                    j.url,
                    "",
                ]
            )
        if len(rows) > 30:
            body.append("See Reports for the remaining jobs.")
    msg = EmailMessage()
    msg["To"] = msg["From"] = p.email
    msg["Subject"] = (
        "Test • " if test else ""
    ) + f"Auto-Applier | {day} | {sum(j.status == 'applied' for j in jobs)} confirmed"
    msg.set_content("\n".join(body))
    with smtplib.SMTP_SSL(
        "smtp.gmail.com", 465, timeout=15, context=ssl.create_default_context()
    ) as smtp:
        smtp.login(p.email, unlock(p.mailkey).decode())
        smtp.send_message(msg)
