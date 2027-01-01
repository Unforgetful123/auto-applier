"""Auto-Applier 2 • personal Flask dashboard and authenticated cron endpoints."""

import csv
import hmac
import io
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool
from werkzeug.utils import secure_filename

from database import Job, Resume, Settings, Site, db, lock, now, prefs, unlock
from engine import browser, scanner, sources
from engine.match import parse_resume, parts

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
app = Flask(__name__, static_folder="public/static", static_url_path="/static")
cloud = bool(os.getenv("VERCEL"))
url = os.getenv("DATABASE_URL", "postgresql://postgres.llejsewjnptiivtkvhai:Supabase%402027@aws-1-ap-northeast-1.pooler.supabase.com:6543/postgres")
if cloud and (
    not url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))
    or not all(
        os.getenv(k)
        for k in ["SECRET_KEY", "DATA_KEY", "DASHBOARD_PASSWORD", "CRON_SECRET"]
    )
):
    raise RuntimeError("Missing production configuration. See DEPLOY.md.")
if not url:
    (ROOT / "data").mkdir(exist_ok=True)
    url = "sqlite:///" + str(ROOT / "data" / "workspace.db")
if url.startswith(("postgresql://", "postgres://")):
    url = "postgresql+psycopg://" + url.split("://", 1)[1]
if url.startswith("postgresql"):
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "poolclass": NullPool,
        "connect_args": {
            "sslmode": "require",
            "prepare_threshold": None,
            "connect_timeout": 8,
        },
    }
if cloud and (
    len(os.environ["DASHBOARD_PASSWORD"]) < 14
    or len(os.environ["SECRET_KEY"]) < 32
    or len(os.environ["CRON_SECRET"]) < 32
):
    raise RuntimeError("Use stronger deployment secrets.")
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    DATA_KEY=os.getenv("DATA_KEY"),
    SQLALCHEMY_DATABASE_URI=url,
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    MAX_CONTENT_LENGTH=3_500_000,
    SESSION_COOKIE_SECURE=cloud,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
)
if url.startswith("postgresql"):
    db.metadata.schema = "auto_applier"
    for table in db.metadata.tables.values():
        table.schema = "auto_applier"
db.init_app(app)
if not app.config["DATA_KEY"] or not os.getenv("DASHBOARD_PASSWORD"):
    raise RuntimeError("Run python setup_local.py first or set deployment secrets.")
Fernet(app.config["DATA_KEY"])
STATUS = {
    "ready": "Ready",
    "review": "Needs review",
    "uncertain": "Verify submission",
    "applied": "Confirmed",
    "manual": "Applied manually",
    "skipped": "Skipped",
    "failed": "Failed",
}


def init():
    if db.engine.dialect.name == "postgresql":
        with db.engine.begin() as con:
            con.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS auto_applier")
    db.create_all()
    if not prefs():
        db.session.add(Settings(id=1))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()


_initialized = False


def equal(a, b):
    return bool(a and b) and hmac.compare_digest(a.encode(), b.encode())


@app.before_request
def protect():
    global _initialized
    if request.endpoint == "static":
        return
    if not cloud and request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.endpoint == "cron":
        if request.method != "GET":
            abort(405)
        if not os.getenv("CRON_SECRET") or not equal(
            request.headers.get("Authorization"), "Bearer " + os.environ["CRON_SECRET"]
        ):
            abort(401)
    else:
        if request.method == "POST" and not equal(
            session.get("csrf"), request.form.get("_csrf")
        ):
            abort(400)
        if request.endpoint != "login" and not session.get("owner"):
            return redirect("/login")
        session.setdefault("csrf", secrets.token_urlsafe(28))
    if request.endpoint != "login" and not _initialized:
        init()
        _initialized = True


@app.after_request
def headers(res):
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
        }
    )
    return res


@app.errorhandler(413)
def large(e):
    flash("Choose a PDF or DOCX under 3 MB.", "bad")
    return redirect("/resumes")


@app.context_processor
def common():
    return dict(
        statuses=STATUS,
        kinds=sources.KINDS,
        mode=browser.browser_mode(),
        cloud=cloud,
        clock=now(),
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if equal(request.form.get("password"), os.environ["DASHBOARD_PASSWORD"]):
            session.clear()
            session.update(owner=True, csrf=secrets.token_urlsafe(28))
            session.permanent = True
            return redirect("/")
        flash("Incorrect dashboard password.", "bad")
    return render_template("login.html", title="Sign in")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.get("/")
def dashboard():
    p = prefs()
    counts = dict(
        db.session.query(Job.status, db.func.count(Job.id)).group_by(Job.status).all()
    )
    jobs = (
        Job.query.filter(Job.status.in_(["ready", "review", "uncertain"]))
        .order_by(
            (Job.status == "uncertain").desc(), Job.score.desc(), Job.created.desc()
        )
        .limit(8)
        .all()
    )
    return render_template(
        "dashboard.html",
        title="Overview",
        p=p,
        counts=counts,
        jobs=jobs,
        sites=Site.query.order_by(Site.id).all(),
        res=db.session.get(Resume, p.resume_id) if p.resume_id else None,
    )


@app.get("/sites")
def sites():
    return render_template(
        "sites.html",
        title="Job sources",
        sites=Site.query.order_by(Site.id).all(),
        resumes=Resume.query.all(),
        edit=db.get_or_404(Site, request.args.get("edit", type=int))
        if request.args.get("edit")
        else None,
    )


def value(k, n=500):
    return request.form.get(k, "").strip()[:n]


def pick_resume():
    return (
        db.get_or_404(Resume, request.form.get("resume_id", type=int)).id
        if value("resume_id")
        else None
    )


@app.post("/sites/save")
def save_site():
    kind = value("kind")
    site = (
        db.get_or_404(Site, request.form.get("id", type=int)) if value("id") else Site()
    )
    try:
        address = sources.site_url(kind, value("url", 2000))
        if not value("name"):
            raise ValueError("Give your source a name.")
        if site.id and site.kind != kind:
            raise ValueError("Add a separate source for a different platform.")
        if site.id and site.account != value("account", 250):
            site.secret = None
        site.name, site.kind, site.url, site.account = (
            value("name", 120),
            kind,
            address,
            value("account", 250),
        )
        site.resume_id = pick_resume()
        if value("clear") or kind != "wellfound":
            site.secret = None
        elif request.form.get("password"):
            site.secret = lock(request.form["password"].encode())
        site.auto = kind == "wellfound" and bool(value("auto"))
        if site.auto and not (site.account and site.secret):
            raise ValueError(
                "Add Wellfound login details to enable automatic applications."
            )
        if (
            site.auto
            and Site.query.filter(Site.auto.is_(True), Site.id != site.id).first()
        ):
            raise ValueError(
                "Choose one Wellfound search for the daily submission batch."
            )
        site.message = (
            "Scan enabled"
            if kind in sources.BOARDS
            else "Alert import / manual"
            if kind in sources.PORTALS
            else "Manual import"
        )
        db.session.add(site)
        db.session.commit()
        flash("Source saved.")
    except (ValueError, IntegrityError) as e:
        db.session.rollback()
        flash(
            str(e)
            if isinstance(e, ValueError)
            else "This source URL is already saved.",
            "bad",
        )
    return redirect("/sites")


@app.post("/sites/<int:i>/<action>")
def manage_site(i, action):
    s = db.get_or_404(Site, i)
    if action == "toggle":
        s.enabled = not s.enabled
    elif action == "delete":
        Job.query.filter_by(source_id=i).update({"source_id": None})
        db.session.delete(s)
    else:
        abort(404)
    db.session.commit()
    return redirect("/sites")


@app.post("/starter")
def starter():
    for name, kind, address in [
        (
            "React · India",
            "wellfound",
            "https://wellfound.com/role/l/react-developer/india",
        ),
        (
            "Razorpay",
            "greenhouse",
            "https://job-boards.greenhouse.io/razorpaysoftwareprivatelimited",
        ),
        ("PostHog", "ashby", "https://jobs.ashbyhq.com/posthog"),
    ] + [(sources.KINDS[k], k, "https://" + d) for k, d in sources.PORTALS.items()]:
        if not Site.query.filter_by(url=address).first():
            db.session.add(
                Site(
                    name=name,
                    url=address,
                    kind=kind,
                    message="Ready for scan"
                    if kind in sources.BOARDS
                    else "Alerts / manual import",
                )
            )
    db.session.commit()
    flash("Starter sources added. You can edit or remove them.")
    return redirect("/sites")


@app.get("/resumes")
def resumes():
    return render_template(
        "resumes.html",
        title="Resumes",
        resumes=Resume.query.order_by(Resume.created.desc()).all(),
        p=prefs(),
    )


@app.post("/resumes/upload")
def upload():
    f = request.files.get("resume")
    try:
        r = parse_resume(secure_filename(f.filename), f.read(), value("skills"))
    except Exception:
        flash(
            "Use a readable PDF or DOCX with selectable text, up to 3 MB and 25 PDF pages.",
            "bad",
        )
        return redirect("/resumes")
    p = prefs()
    db.session.add(r)
    db.session.flush()
    if not p.resume_id:
        p.resume_id = r.id
    db.session.commit()
    flash("Resume saved and skills extracted.")
    return redirect("/resumes")


@app.get("/resumes/<int:i>")
def download(i):
    r = db.get_or_404(Resume, i)
    return send_file(
        io.BytesIO(unlock(r.blob)), download_name=r.name, as_attachment=True
    )


@app.post("/resumes/<int:i>/<action>")
def manage_resume(i, action):
    r = db.get_or_404(Resume, i)
    p = prefs()
    if action == "activate":
        p.resume_id = i
    elif action == "delete":
        if p.resume_id == i:
            p.resume_id = None
        Site.query.filter_by(resume_id=i).update({"resume_id": None, "auto": False})
        db.session.delete(r)
    elif action == "skills":
        r.skills = parts(value("skills", 2000))[:100]
    else:
        abort(404)
    p.live = False
    db.session.commit()
    flash(
        "Resume updated. Automatic submission is paused until you enable it in Settings."
    )
    return redirect("/resumes")


@app.route("/settings", methods=["GET", "POST"])
def settings():
    p = prefs()
    if request.method == "POST":
        try:
            for k in ["roles", "locations", "remote", "exclude", "note"]:
                setattr(p, k, value(k, 1500))
            if not parts(p.roles):
                raise ValueError("Add at least one job title.")
            for k, lo, hi in [
                ("years", 0, 60),
                ("cutoff", 1, 100),
                ("cap", 1, 5),
                ("floor", 0, 999999999),
            ]:
                n = request.form.get(k, type=int)
                if n is None or not lo <= n <= hi:
                    raise ValueError("Check numeric preferences.")
                setattr(p, k, n)
            if p.email != value("email", 250) or value("clear"):
                p.mailkey = None
            p.email = value("email", 250)
            if value("app_password"):
                p.mailkey = lock(value("app_password").replace(" ", "").encode())
            for k in ["scheduled", "live", "reports", "alerts"]:
                setattr(p, k, bool(value(k)))
            if (p.alerts or p.reports) and not (p.email and p.mailkey):
                raise ValueError("Add Gmail and an app password for mail features.")
            if p.live and not (
                p.note
                and Site.query.filter_by(enabled=True, auto=True).first()
                and browser.browser_mode() != "Off"
            ):
                raise ValueError(
                    "To go live, configure a browser, a Wellfound source with auto-apply, and an introduction."
                )
            db.session.commit()
            flash("Preferences saved.")
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "bad")
        return redirect("/settings")
    return render_template("settings.html", title="Settings", p=p)


@app.post("/scan")
def scan():
    flash(scanner.scan(live=value("action") == "apply"))
    return redirect("/reports")


@app.post("/sites/<int:i>/check")
def check_site(i):
    site = db.get_or_404(Site, i)
    if site.kind != "wellfound" or not site.enabled:
        abort(400)
    message = scanner.check_form(site)
    flash(message, "success" if message.startswith("Preview passed.") else "bad")
    return redirect("/sites")


@app.post("/test-email")
def test_email():
    flash(scanner.send_report(test=True))
    return redirect("/settings")


@app.get("/cron/<action>")
def cron(action):
    p = prefs()
    if action == "scan":
        result = scanner.scan(live=True) if p.scheduled else "Schedule disabled"
    elif action == "report":
        result = scanner.send_report() if p.reports else "Report disabled"
    else:
        abort(404)
    return jsonify(result=result)


@app.post("/add-job")
def add_job():
    s = db.get_or_404(Site, request.form.get("source", type=int))
    rid = s.resume_id or prefs().resume_id
    address = value("url", 2000)
    if (
        not rid
        or not sources.safe(address)
        or not value("title")
        or not value("company")
    ):
        flash("Choose a resume first and enter a title, company and HTTPS link.", "bad")
    elif Job.query.filter_by(key=sources.job_id(address)).first():
        flash("Already tracked.", "bad")
    else:
        raw = {
            k: value(k, 12000 if k == "description" else 2000)
            for k in ["title", "company", "location", "url", "description"]
        }
        scanner.record(s, raw, db.session.get(Resume, rid), prefs())
        db.session.commit()
        flash("Job saved for manual review.")
    return redirect("/reports")


@app.post("/jobs/<int:i>")
def update_job(i):
    j = db.get_or_404(Job, i)
    action = value("action")
    if j.status == "applied" or action not in ("manual", "skipped", "review"):
        abort(400)
    j.status = action
    j.reference = {
        "manual": "Marked applied by owner",
        "skipped": "Dismissed by owner",
        "review": "Manual follow-up only",
    }[action]
    j.changed = now()
    db.session.commit()
    return redirect("/reports")


@app.get("/reports")
def reports():
    a = request.args
    q = Job.query
    if a.get("status") in STATUS:
        q = q.filter_by(status=a["status"])
    if a.get("source"):
        q = q.filter_by(source=a["source"])
    if a.get("q"):
        term = a["q"].strip()
        q = q.filter(
            db.or_(
                Job.title.icontains(term, autoescape=True),
                Job.company.icontains(term, autoescape=True),
            )
        )
    try:
        if a.get("from"):
            q = q.filter(Job.changed >= datetime.strptime(a["from"], "%Y-%m-%d"))
        if a.get("to"):
            q = q.filter(
                Job.changed < datetime.strptime(a["to"], "%Y-%m-%d") + timedelta(days=1)
            )
    except (ValueError, OverflowError):
        abort(400)
    q = q.order_by(Job.changed.desc(), Job.score.desc(), Job.id.desc())
    if a.get("export"):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Updated IST",
                "Status",
                "Title",
                "Company",
                "Location",
                "Source",
                "Resume",
                "Score",
                "Match",
                "Result",
                "URL",
            ]
        )
        for j in q.yield_per(100):
            fields = [
                j.changed,
                STATUS[j.status],
                j.title,
                j.company,
                j.location,
                j.source,
                j.document,
                j.score,
                j.reason,
                j.reference,
                j.url,
            ]
            writer.writerow(
                [
                    ("'" + str(x))
                    if str(x).lstrip().startswith(("=", "-", "+", "@"))
                    else x
                    for x in fields
                ]
            )
        return Response(
            "\ufeff" + buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=auto-applier.csv"},
        )
    page = db.paginate(
        q.statement,
        page=max(1, a.get("page", 1, type=int)),
        per_page=30,
        error_out=False,
    )

    def link(**kw):
        return url_for("reports", **{**a.to_dict(), **kw})

    return render_template(
        "reports.html",
        title="Reports",
        page=page,
        jobs=page.items,
        link=link,
        sites=Site.query.all(),
        names=[x[0] for x in db.session.query(Job.source).distinct().all()],
        p=prefs(),
    )


if __name__ == "__main__":
    from waitress import serve

    print("Open http://127.0.0.1:5000", flush=True)
    serve(app, host="127.0.0.1", port=5000, threads=6)
