"""Run with python -m unittest discover -s tests. No external requests or email."""

import io
import os
import secrets
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

os.environ.pop("VERCEL", None)
os.environ.update(
    DATA_KEY=Fernet.generate_key().decode(),
    SECRET_KEY=secrets.token_hex(32),
    DASHBOARD_PASSWORD=secrets.token_hex(18),
    CRON_SECRET=secrets.token_hex(36),
    DATABASE_URL="sqlite://",
)
from datetime import datetime, timezone

from docx import Document

from app import Job, Resume, Site, app, db, init, lock, prefs, unlock
from engine import mailer, scanner, sources
from engine.match import assess


def listing():
    return dict(
        title="React Frontend Developer",
        company="Example",
        location="Remote · India",
        type="FULL_TIME",
        posted=datetime.now(timezone.utc).isoformat(),
        verified=True,
        years=2,
        description="React and JavaScript",
        url="https://wellfound.com/jobs/123-example",
    )


class Checks(unittest.TestCase):
    def setUp(self):
        app.testing = True
        self.ctx = app.app_context()
        self.ctx.push()
        db.drop_all()
        init()
        self.t = app.test_client()
        with self.t.session_transaction() as sess:
            sess.update(owner=True, csrf="check")
        self.s = Site(
            name="India search",
            kind="wellfound",
            url="https://wellfound.com/role/l/react-developer/india",
        )
        self.r = Resume(
            name="test.docx", blob=lock(b"private"), skills=["React", "JavaScript"]
        )
        db.session.add_all([self.s, self.r])
        db.session.flush()
        prefs().resume_id = self.r.id
        db.session.commit()

    def tearDown(self):
        self.ctx.pop()

    def post(self, path, **data):
        return self.t.post(path, data={"_csrf": "check", **data}, follow_redirects=True)

    def test_auth(self):
        t = app.test_client()
        self.assertEqual(t.get("/reports").status_code, 302)
        self.assertEqual(t.get("/cron/scan").status_code, 401)
        self.assertEqual(self.t.post("/scan").status_code, 400)
        self.assertIn(
            "disabled",
            t.get(
                "/cron/scan",
                headers={"Authorization": "Bearer " + os.environ["CRON_SECRET"]},
            ).json["result"],
        )

    def test_matching(self):
        j = listing()
        self.assertEqual(assess(j, self.r, prefs())[1], "ready")
        for overrides, result in [
            ({"years": 5}, "skipped"),
            ({"type": "contract"}, "skipped"),
            ({"location": "Remote US"}, "review"),
            ({"verified": False}, "review"),
            ({"title": "Senior React Developer"}, "skipped"),
        ]:
            self.assertEqual(assess(dict(j, **overrides), self.r, prefs())[1], result)
        prefs().floor = 700000
        self.assertEqual(assess(j, self.r, prefs())[1], "review")

    def test_sites_and_documents(self):
        self.post("/starter")
        self.post("/starter")
        self.assertEqual(Site.query.count(), 8)
        for page in [
            "/",
            "/reports",
            "/settings",
            "/sites",
            "/resumes",
            "/sites?edit=1",
        ]:
            self.assertEqual(self.t.get(page).status_code, 200)
        doc = Document()
        doc.add_paragraph("Developer working on React Native, Django and Node.js")
        buf = io.BytesIO()
        doc.save(buf)
        raw = buf.getvalue()
        self.post("/resumes/upload", resume=(io.BytesIO(raw), "one.docx"))
        r = Resume.query.filter_by(name="one.docx").one()
        self.assertIn("Node.js", r.skills)
        self.assertNotEqual(raw, r.blob)
        self.assertEqual(raw, self.t.get("/resumes/" + str(r.id)).data)
        self.post("/resumes/upload", resume=(io.BytesIO(b"bad"), "bad.pdf"))
        self.assertEqual(Resume.query.count(), 2)

    def test_duplicate_and_report(self):
        with (
            patch("engine.sources.listings", return_value=[listing(), listing()]),
            patch("engine.sources.get"),
            patch("engine.sources.detail", return_value=listing()),
            patch("engine.browser.session") as bs,
        ):
            self.post("/scan")
            self.post("/scan")
            self.assertFalse(bs.called)
        self.assertEqual(Job.query.count(), 1)
        self.assertEqual(Job.query.one().status, "ready")
        self.assertIn(
            b"Example", self.t.get("/reports?status=ready&q=exam&export=1").data
        )
        self.assertNotIn(
            b"Example", self.t.get("/reports?status=applied&export=1").data
        )
        self.assertNotIn(b"Example", self.t.get("/reports?to=2000-01-01&export=1").data)
        self.post("/jobs/1", action="manual")
        self.assertEqual(Job.query.one().status, "manual")

    def test_uncertain(self):
        j = scanner.record(self.s, listing(), self.r, prefs())
        self.s.auto = prefs().live = True
        db.session.commit()

        def lost(page, job, note, send):
            send()
            raise TimeoutError()

        with patch("engine.browser.submit", side_effect=lost):
            scanner.attempt(j, self.s, prefs(), None)
        self.assertEqual(j.status, "uncertain")
        self.assertIsNotNone(j.attempted)
        with (
            patch("engine.sources.listings", return_value=[listing()]),
            patch("engine.browser.session") as bs,
        ):
            scanner.scan(True)
            self.assertFalse(bs.called)

    def test_email(self):
        p = prefs()
        p.email = "owner@example.org"
        p.mailkey = lock(b"example")
        db.session.commit()
        with patch("engine.mailer.smtplib.SMTP_SSL") as smtp:
            scanner.send_report()
            scanner.send_report()
            server = smtp.return_value.__enter__.return_value
            server.send_message.assert_called_once()
            self.assertIn(
                "0 confirmed", server.send_message.call_args.args[0]["Subject"]
            )
        self.assertEqual(
            len(
                list(
                    mailer.links(
                        '<a href="https://www.linkedin.com/jobs/view/1234">React Developer</a><a href="https://linkedin.com.example.org/jobs/view/1234">Other job</a>',
                        "linkedin",
                    )
                )
            ),
            1,
        )

    def test_source_safety(self):
        for url in [
            "https://wellfound.com.evil.org/role/x",
            "https://localhost/role/y",
            "https://wellfound.com@bad.com/jobs/abc",
            "http://wellfound.com/role/abc",
        ]:
            self.assertRaises(ValueError, sources.site_url, "wellfound", url)
        self.assertEqual(
            sources.job_id("https://wellfound.com/jobs/12-title"),
            sources.job_id("https://wellfound.com/jobs/12-new?utm_source=a"),
        )

    def test_credentials(self):
        self.post(
            "/sites/save",
            id="1",
            name="Search",
            kind="wellfound",
            url=self.s.url,
            account="user@example.org",
            password="test-credential",
            auto="on",
        )
        self.assertEqual(unlock(self.s.secret), b"test-credential")
        self.assertNotIn(b"test-credential", self.t.get("/sites?edit=1").data)

    def test_guard(self):
        token = scanner.acquire("scan", 50)
        self.assertIsNone(scanner.acquire("scan", 50))
        scanner.release(token)
        self.assertIsNotNone(scanner.acquire("scan", 50))
