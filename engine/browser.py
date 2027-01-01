"""Only the Wellfound profile + note flow is eligible for browser submission."""

import os
import re
from contextlib import contextmanager
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from database import unlock
from engine.match import norm
from engine.sources import WF


class Review(Exception):
    pass


def browser_mode():
    if os.getenv("CF_ACCOUNT_ID") and os.getenv("CF_API_TOKEN"):
        return "Cloudflare"
    if not os.getenv("VERCEL") and os.getenv("LOCAL_BROWSER") == "1":
        return "Local Chromium"
    return "Off"


@contextmanager
def session():
    with sync_playwright() as pw:
        if browser_mode() == "Cloudflare":
            account = os.environ["CF_ACCOUNT_ID"]
            if not re.fullmatch("[0-9A-Fa-f]{32}", account):
                raise Review("Check Cloudflare account ID.")
            browser = pw.chromium.connect_over_cdp(
                f"wss://api.cloudflare.com/client/v4/accounts/{account}/browser-run/devtools/browser",
                headers={"Authorization": "Bearer " + os.environ["CF_API_TOKEN"]},
                timeout=15000,
            )
        elif browser_mode() == "Local Chromium":
            browser = pw.chromium.launch(
                headless=os.getenv("SHOW_BROWSER") != "1",
                executable_path=os.getenv("CHROME_PATH") or None,
            )
        else:
            raise Review("Configure a browser connection first.")
        try:
            ctx = browser.new_context(accept_downloads=False, service_workers="block")
            page = ctx.new_page()
            page.set_default_timeout(5000)
            page.set_default_navigation_timeout(16000)

            def guard(route):
                req = route.request
                if (
                    req.is_navigation_request()
                    and req.frame == page.main_frame
                    and urlsplit(req.url).netloc != "wellfound.com"
                ):
                    return route.abort()
                return route.continue_()

            page.route("**/*", guard)
            yield page
        finally:
            browser.close()


def check(page):
    if not page.url.startswith(WF + "/"):
        raise Review("External application. Open it manually.")
    if page.locator(
        'iframe[src*="captcha"]:visible, iframe[src*="challenges.cloudflare"]:visible, input[autocomplete="one-time-code"]:visible'
    ).count() or re.search(
        "verify you are human|verification code|verify your email|security check|unusual activity|just a moment",
        page.locator("body").inner_text(),
        re.I,
    ):
        raise Review("Sign-in verification required. Open Wellfound manually.")


def login(page, site):
    if not site.account or not site.secret:
        raise Review("Save your Wellfound login in Sources.")
    page.goto(WF + "/login", wait_until="domcontentloaded")
    check(page)
    form = page.locator("form:has(input#user_password)")
    if form.count() != 1 or not form.evaluate(
        "el => new URL(el.action).origin === 'https://wellfound.com' && el.method.toLowerCase()==='post'"
    ):
        raise Review("Login form unavailable. Check your Wellfound account.")
    form.locator("#user_email").fill(site.account)
    form.locator("#user_password").fill(unlock(site.secret).decode())
    form.locator('[type="submit"]').click()
    try:
        page.wait_for_url(
            lambda u: urlsplit(u).path.rstrip("/") not in ("/login", "/users/sign_in"),
            timeout=9000,
            wait_until="domcontentloaded",
        )
    except Exception:
        raise Review(
            "Sign-in needs your attention. Check your password or verification."
        )
    check(page)
    if page.locator("input[type=password]:visible").count():
        raise Review("Sign-in incomplete.")


def submit(page, job, note, before_send):
    if not re.fullmatch(r"https://wellfound\.com/jobs/\d+[-\w]*", job.url):
        raise Review("Unsupported application URL.")
    page.goto(job.url, wait_until="domcontentloaded")
    check(page)
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    label = f"{job.company} — {job.title}"
    path = urlsplit(page.url).path.rstrip("/")

    if path != urlsplit(job.url).path:
        if path in ("/login", "/users/sign_in"):
            raise Review(
                f"{label}: Wellfound returned to sign-in."
            )

        if path.startswith("/jobs/"):
            raise Review(
                f"{label}: job URL changed. Check the saved link."
            )

        raise Review(
            f"{label}: redirected away from the job page."
        )

    headings = page.locator("h1:visible")

    try:
        headings.first.wait_for(
            state="visible",
            timeout=10000
        )
    except PlaywrightTimeout:
        raise Review(
            f"{label}: no visible job title after 10 seconds."
        )

    check(page)

    if urlsplit(page.url).path.rstrip("/") != path:
        raise Review(
            f"{label}: page redirected while loading."
        )

    titles = headings.all_inner_texts()

    if len(titles) != 1 or not norm(job.title):
        raise Review(
            f"{label}: could not identify one clear job title."
        )

    if norm(titles[0]) not in {
        norm(job.title),
        norm(f"{job.title} at {job.company}"),
    }:
        raise Review(
            f"{label}: title mismatch. Page shows {titles[0][:90]!r}."
        )
    if norm(job.company) not in norm(page.locator("body").inner_text()):
        raise Review("Employer mismatch.")
    if page.get_by_text(
        re.compile(
            r"^(Applied|Already applied|Application sent|Application submitted)$", re.I
        )
    ).count():
        raise Review("Possible earlier application. Verify in your account.")
    apply = page.get_by_role("button", name=re.compile("^Apply Now$", re.I))
    if not apply.count():
        raise Review("No supported Apply Now button.")
    apply.first.click()
    check(page)
    dialog = page.locator(
        "[role=dialog]:visible, dialog:visible, [aria-modal=true]:visible"
    )
    dialog.first.wait_for(timeout=5000)
    if (
        dialog.count() != 1
        or dialog.locator(
            "input:not([type=hidden]),select,[contenteditable=true],[role=combobox],[role=checkbox],[role=radio]"
        ).count()
    ):
        raise Review("Extra questions or a different form. Finish manually.")
    field = dialog.locator("textarea:visible")
    if field.count() != 1 or not note.strip():
        raise Review("A saved introduction and one note field are required.")
    label = field.evaluate(
        "e => [e.name,e.placeholder,e.getAttribute('aria-label'),...Array.from(e.labels||[]).map(l=>l.innerText)].join(' ')"
    )
    if not re.search(
        r"note|introduction|cover.?letter|message|interested|interest in", label, re.I
    ):
        raise Review("Check the application question manually.")
    field.fill(note.replace("{role}", job.title).replace("{company}", job.company))
    button = dialog.get_by_role("button", name=re.compile("^Send Application$", re.I))
    if button.count() != 1 or not button.is_enabled():
        raise Review("Send button unavailable.")
    check(page)
    receipt = page.get_by_text(
        re.compile(
            r"^(?:Your )?application (?:has been |was )?(?:successfully )?(?:sent|submitted)(?: successfully)?[.!]?$|^You have successfully applied[.!]?$",
            re.I,
        )
    )
    if receipt.count():
        raise Review("Existing confirmation on page. Check manually.")
    if before_send is None:
        return "Supported form found. Stopped before Send Application."
    before_send()
    button.click()
    receipt.first.wait_for(state="visible", timeout=9000)
    if page.url.split("?")[0].rstrip("/") != job.url:
        raise Review("Check the submission in your Wellfound account.")
    return receipt.first.inner_text()[:120]
