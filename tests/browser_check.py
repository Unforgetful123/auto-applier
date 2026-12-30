"""Isolated Chromium smoke test. All job-site traffic is fulfilled locally."""

import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace

from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

os.environ.pop("VERCEL", None)
os.environ.update(
    DATA_KEY=Fernet.generate_key().decode(),
    SECRET_KEY=secrets.token_hex(32),
    DASHBOARD_PASSWORD=secrets.token_hex(18),
    DATABASE_URL="sqlite://",
)
from app import app, lock
from engine import browser

app.testing = True
server = make_server("127.0.0.1", 0, app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = "http://127.0.0.1:" + str(server.server_port)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None)
    page = b.new_page()
    page.set_default_timeout(4500)
    page.goto(base)
    page.fill("input[name=password]", os.environ["DASHBOARD_PASSWORD"])
    page.click("button")
    page.get_by_text("Add starter sources").click()
    page.get_by_text("Saved sources").wait_for()
    page.goto(base + "/resumes")
    from docx import Document

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "resume.docx"
        d = Document()
        d.add_paragraph("React Native developer with Python and JavaScript experience.")
        d.save(path)
        page.set_input_files("input[type=file]", str(path))
        page.get_by_text("Upload & extract skills").click()
        page.get_by_text("React Native", exact=True).wait_for()
    page.goto(base + "/settings")
    page.get_by_text("Save settings", exact=True).click()
    page.get_by_text("Preferences saved.").wait_for()
    page.goto(base + "/reports")
    page.get_by_text("Add a job manually").click()
    for k, v in [
        ("title", "Frontend Developer"),
        ("company", "Sample Company"),
        ("url", "https://example.org/jobs/7"),
        ("location", "Remote India"),
        ("description", "Python React JavaScript"),
    ]:
        page.fill(f"[name={k}]", v)
    page.get_by_text("Save job", exact=True).click()
    page.get_by_text("Match details & actions").wait_for()
    for w in [1366, 375]:
        page.set_viewport_size({"width": w, "height": 860})
        for path in ["/", "/sites", "/reports", "/resumes", "/settings"]:
            page.goto(base + path)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), (w, path)
            if path == "/" and os.getenv("CHECK_PREVIEW"):
                page.screenshot(path=os.getenv("CHECK_PREVIEW") + str(w) + ".png")
    print("Dashboard passed on desktop and mobile.")
    pg = b.new_page()
    pg.set_default_timeout(1500)
    job = SimpleNamespace(
        title="React Engineer",
        company="Sample Corp",
        url="https://wellfound.com/jobs/123-example",
    )

    def route(req):
        path = req.request.url
        if path == "https://wellfound.com/login":
            html = '<form action="/home" method="post"><input id="user_email"><input id="user_password" type="password"><input type="submit"></form>'
        elif path == "https://wellfound.com/home":
            html = "<h1>Home</h1>"
        elif path == job.url:
            html = (
                """<h1>React Engineer</h1>Sample Corp
            <button onclick="document.querySelector('dialog').showModal()">Apply Now</button>
            <dialog><textarea placeholder="Add a note"></textarea>"""
                + extra
                + """
            <button onclick="this.parentNode.innerHTML='<strong>Application sent!</strong>'">Send Application</button></dialog>"""
            )
        else:
            return req.abort()
        req.fulfill(content_type="text/html", body=html)

    pg.route("**/*", route)
    with app.app_context():
        browser.login(
            pg, SimpleNamespace(account="test@example.org", secret=lock(b"dummy"))
        )
    extra = "<select><option>Question</option></select>"
    events = []
    try:
        browser.submit(pg, job, "Hello {company}", lambda: events.append(1))
    except browser.Review:
        pass
    else:
        raise AssertionError("Unanswered question accepted")
    assert not events
    extra = ""
    assert "Stopped before" in browser.submit(pg, job, "Hello {company}", None)
    assert not events and pg.get_by_role("button", name="Send Application").is_visible()
    assert (
        browser.submit(pg, job, "Hello {company}", lambda: events.append(1))
        == "Application sent!"
    )
    assert events == [1]
    print("Offline Wellfound sign-in, extra question, one send and receipt passed.")
    b.close()
server.shutdown()
