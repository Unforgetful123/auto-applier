import secrets
import time
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from database import Guard, Job, Resume, Site, db, now, prefs
from engine import browser, mailer, sources
from engine.match import assess


def acquire(key, seconds):
    owner = secrets.token_hex(16)
    Guard.query.filter(Guard.until <= now()).delete()
    db.session.add(
        Guard(key=key, owner=owner, until=now() + timedelta(seconds=seconds))
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return None
    return owner


def release(owner):
    Guard.query.filter_by(owner=owner).delete()
    db.session.commit()


def record(site, raw, res, p, old=None):
    score, status, why = assess(raw, res, p)
    job = old or Job(
        key=sources.job_id(raw["url"]), source_id=site.id, source=site.name
    )
    if old and (
        old.attempted
        or old.status not in ("review", "ready", "skipped")
        or old.reference
    ):
        return old
    if old and old.source_id != site.id:
        return old
    if old and (old.score, old.status, old.reason, old.document) != (
        score,
        status,
        why,
        res.name,
    ):
        old.changed = now()
    job.title = raw["title"][:240]
    job.company = raw["company"][:180]
    job.location = (raw.get("location") or "")[:200]
    job.url = raw["url"]
    job.detail = raw
    job.document = res.name
    job.score, job.status, job.reason = score, status, why
    db.session.add(job)
    return job


def attempt(job, site, p, page):
    def validate(reserved):
        db.session.refresh(p)
        db.session.refresh(site)
        db.session.refresh(job)
        if (
            not p.live
            or not site.enabled
            or not site.auto
            or site.kind != "wellfound"
            or job.source_id != site.id
            or job.status != ("uncertain" if reserved else "ready")
            or bool(job.attempted) != reserved
            or (not reserved and job.reference)
            or (job.url, job.company, job.title, p.note, site.account) != snapshot
        ):
            raise browser.Review("Application paused or preferences changed.")
        rid = site.resume_id or p.resume_id
        res = db.session.get(Resume, rid) if rid else None
        if (
            not res
            or job.document != res.name
            or assess(job.detail, res, p)[1] != "ready"
        ):
            raise browser.Review("Match or resume changed. Review this job.")

    snapshot = (job.url, job.company, job.title, p.note, site.account)

    def reserve():
        validate(False)
        start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        if Job.query.filter(Job.attempted >= start).count() >= p.cap:
            raise browser.Review("Daily submission limit reached.")
        job.attempted = job.changed = now()
        job.status = "uncertain"
        job.reference = (
            "Submission started. Verify in Wellfound before any further action."
        )
        db.session.commit()
        return lambda: validate(True)

    try:
        proof = browser.submit(page, job, p.note, reserve)
        if not proof or not job.attempted:
            raise browser.Review("No receipt.")
        job.status = "applied"
        job.reference = proof
    except Exception as err:
        if job.attempted and job.status == "uncertain":
            if isinstance(err, browser.Queued):
                job.reference = str(err)
            else:
                job.reference = "An application action may have occurred. Verify in Wellfound Applied before any retry."
        elif not job.attempted and job.status == "ready" and not job.reference:
            job.status = "review"
            job.reference = (
                str(err)
                if isinstance(err, browser.Review)
                else "Browser could not verify this form. Check it manually."
            )
    job.changed = now()
    db.session.commit()


def _hold_for_review(job, reason):
    # Nonempty references are preserved by record() on subsequent scans.
    # Do not overwrite an owner's concurrent decision or a live attempt.
    held = Job.query.filter(
        Job.id == job.id, Job.status == "ready", Job.attempted.is_(None),
        db.or_(Job.reference == "", Job.reference.is_(None)),
    ).update({
        Job.status: "review", Job.changed: now(),
        Job.reference: "Manual review only. " + reason,
    }, synchronize_session=False)
    db.session.commit()
    return bool(held)


def check_form(site):
    """One login, at most three candidates. Live submission is never requested."""
    if site.kind != "wellfound" or not site.enabled:
        return "Enable a Wellfound source first."
    if browser.browser_mode() == "Off" or not site.secret or not site.account:
        return "Configure the browser and save a Wellfound login first."
    owner = acquire("scan", 600)
    if not owner:
        return "A scan or check is in progress."
    try:
        return _preview_batch(site)
    finally:
        db.session.rollback()
        release(owner)


def _preview_batch(site):
    jobs = (
        Job.query.filter(
            Job.source_id == site.id, Job.status == "ready",
            Job.attempted.is_(None), db.or_(Job.reference == "", Job.reference.is_(None)),
        )
        .order_by(Job.score.desc(), Job.id.asc())
        .limit(3).all()
    )
    if not jobs:
        return "No Ready jobs for this source. See Reports or run Scan now."
    # Only previews use this timer. Never clear or change live/report guards.
    if not acquire("wellfound-form-preview", 120):
        return "Wait two minutes from the last form check, then retry. Preview did not click Apply."
    results = []
    success = False
    step = "Cloudflare or local browser startup"
    try:
        deadline = time.monotonic() + 85
        with browser.session() as page:
            step = "Wellfound sign-in"
            browser.login(page, site)
            for job in jobs:
                if time.monotonic() >= deadline:
                    results.append("Time limit reached. Run another check later.")
                    break
                db.session.refresh(job)
                if job.status != "ready" or job.reference or job.attempted:
                    continue
                label = f"#{job.id} {job.company[:60]} — {job.title[:95]}"
                step = "opening " + label
                try:
                    outcome = browser.preview(page, job)
                except browser.ListingReview as exc:
                    if _hold_for_review(job, str(exc)):
                        results.append(f"{label} — {exc} Moved to Needs review.")
                    continue
                results.append(f"{label} — {outcome}")
                success = True
                break
    except browser.Review as exc:
        results.append(f"Stopped during {step}. {exc}")
    except Exception:
        db.session.rollback()
        results.append(f"Interrupted during {step}. Check the browser connection or form manually.")
    prefix = "Preview passed." if success else "Preview incomplete."
    msg = f"{prefix} Preview did not click Apply. " + " | ".join(results or ["No eligible job remained."])
    site.message = msg
    db.session.commit()
    return msg


def scan(live=False):
    owner = acquire("scan", 600)
    if not owner:
        return "Another scan is running. Check again in a few minutes."
    try:
        return _scan(live)
    finally:
        db.session.rollback()
        release(owner)


def _scan(live):
    p = prefs()
    start = time.monotonic()
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    sites = (
        Site.query.filter_by(enabled=True)
        .order_by(Site.last.asc().nullsfirst(), Site.id)
        .all()
    )
    if not sites:
        return "Enable a source first."
    if not p.resume_id and not any(s.resume_id for s in sites):
        return "Upload a resume first."
    queue = []
    pending = len(sites)
    imported = 0
    errors = 0
    mail_sites = [s for s in sites if s.kind in sources.PORTALS]
    alerts = {}
    if p.alerts and mail_sites:
        try:
            alerts = mailer.inbox(p, mail_sites)
        except Exception:
            alerts = None
    for site in sites:
        if time.monotonic() - start > 105:
            break
        pending -= 1
        res = (
            db.session.get(Resume, site.resume_id or p.resume_id)
            if site.resume_id or p.resume_id
            else None
        )
        site.last = now()
        try:
            if not res:
                raise sources.SourceError("Choose a resume.")
            if site.kind == "other" or (site.kind in sources.PORTALS and not p.alerts):
                site.message = (
                    "Manual import"
                    if site.kind == "other"
                    else "Manual import · Gmail alerts off"
                )
                db.session.commit()
                continue
            if site.kind in sources.PORTALS and alerts is None:
                raise sources.SourceError(
                    "Could not read Gmail. Check the AutoApplier label and app password."
                )
            rows = (
                alerts[site.id]
                if site.kind in sources.PORTALS
                else sources.listings(site)
            )
            rows = {
                sources.job_id(j["url"]): j
                for j in rows
                if j.get("title") and sources.safe(j.get("url", ""))
            }
            known = {j.key: j for j in Job.query.filter(Job.key.in_(list(rows))).all()}
            count = details = miss = 0
            ordered = sorted(
                rows.items(),
                key=lambda pair: (
                    (
                        0
                        if live
                        and pair[0] in known
                        and known[pair[0]].status == "ready"
                        else 2
                        if pair[0] in known and known[pair[0]].detail.get("verified")
                        else 1
                    ),
                    -assess(pair[1], res, p)[0],
                ),
            )
            for key, raw in ordered:
                old = known.get(key)
                if old and (old.attempted or old.reference or old.source_id != site.id):
                    continue
                fresh = False
                if site.kind == "wellfound":
                    if old and old.detail.get("verified"):
                        raw = old.detail
                    if (
                        assess(raw, res, p)[1] != "skipped"
                        and details < 5
                        and time.monotonic() - start < 95
                    ):
                        details += 1
                        try:
                            raw = sources.detail(
                                rows[key], sources.get(raw["url"]).content
                            )
                            fresh = True
                        except Exception:
                            miss += 1
                            raw = dict(raw, verified=False)
                    else:
                        raw = dict(raw, verified=False) if not old else old.detail
                job = record(site, raw, res, p, old)
                if not old:
                    count += 1
                if (
                    site.kind == "wellfound"
                    and site.auto
                    and job.status == "ready"
                    and raw.get("verified")
                    and fresh
                ):
                    queue.append((site, job))
            site.message = f"{len(rows)} found · {count} new" + (
                f" · {miss} details unavailable" if miss else ""
            )
            db.session.commit()
            imported += count
        except Exception as err:
            db.session.rollback()
            site.last = now()
            site.message = (
                str(err)
                if isinstance(err, sources.SourceError)
                else "Scan failed. Check source access and format."
            )
            errors += 1
            db.session.commit()
    sent = 0
    status = ""
    if live and p.live and queue:
        remaining = p.cap - Job.query.filter(Job.attempted >= today).count()
        if remaining <= 0:
            status = "Daily limit reached."
        elif browser.browser_mode() == "Off":
            status = "Browser not configured."
        elif not p.note.strip():
            status = "Save an introduction first."
        elif time.monotonic() - start > 120:
            status = "Browser deferred until next run."
        elif not acquire("browser-" + str(today.date()), 90000):
            status = "Daily browser batch already used."
        else:
            site = queue[0][0]
            try:
                stop = time.monotonic() + 80
                with browser.session() as page:
                    browser.login(page, site)
                    for s, j in sorted(queue, key=lambda pair: -pair[1].score):
                        if (
                            remaining <= 0
                            or time.monotonic() >= stop
                            or time.monotonic() - start > 205
                        ):
                            break
                        if s.id != site.id:
                            continue
                        attempt(j, s, p, page)
                        if j.attempted:
                            remaining -= 1
                        if j.status == "applied":
                            sent += 1
                        if j.status in ("review", "uncertain"):
                            status = "Browser paused. Check Reports and Wellfound Applied before retrying."
                            break
            except Exception as err:
                db.session.rollback()
                status = (
                    str(err)
                    if isinstance(err, browser.Review)
                    else "Browser run interrupted. Check credentials and connection."
                )
                site.message = status
                errors += 1
    if pending:
        status += f" {pending} sources deferred to next scan."
    p.last_scan = now()
    p.scan_status = f"{imported} new · {sent} confirmed · {errors} errors. " + status
    db.session.commit()
    return p.scan_status


def send_report(test=False):
    p = prefs()
    if not p.mailkey or not p.email:
        return "Save your Gmail settings first."
    if not test and not acquire("report-" + str(now().date()), 90000):
        return "Today’s report was already attempted."
    try:
        mailer.report(p, test)
        p.mail_status = ("Test sent" if test else "Report sent") + now().strftime(
            " · %d %b %H:%M IST"
        )
    except Exception:
        p.mail_status = "Email failed. Verify Gmail credentials and SMTP connectivity."
    db.session.commit()
    return p.mail_status
