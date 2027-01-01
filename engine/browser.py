"""Wellfound listing inspection and separately authorized applications. Revision 3."""

import os
import re
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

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


class ListingReview(Review):
    """Only this job needs review. Session-wide errors must stop the batch."""


_PREVIOUS = re.compile(
    r"^(?:[✓✔]\s*)?(?:(?:you(?:'ve| have) )?(?:already )?applied(?: for this (?:job|role))?"
    r"|(?:your )?application (?:has been |was )?(?:successfully )?(?:sent|submitted)"
    r"(?: successfully)?|you have successfully applied)[.!]?$", re.I
)
_RECEIPT = re.compile(
    r"^(?:[✓✔]\s*)?(?:(?:your )?application (?:has been |was )?(?:successfully )?"
    r"(?:sent|submitted)(?: successfully)?|you have successfully applied)[.!]?$",
    re.I,
)
_DIALOG = "[role=dialog]:visible, dialog:visible, [aria-modal=true]:visible"


def _verify_path(page, job):
    check(page)
    path = urlsplit(page.url).path.rstrip("/")
    if path in ("/login", "/users/sign_in") or page.locator("input[type=password]:visible").count():
        raise Review("Wellfound returned to sign-in. Check your account manually.")
    if path != urlsplit(job.url).path:
        if path.startswith("/jobs/"):
            raise ListingReview("The job URL changed. Check the saved link.")
        raise Review("Wellfound redirected away from the listing. Check sign-in.")


def _verify_identity(page, job):
    _verify_path(page, job)
    titles = page.locator("h1:visible").all_inner_texts()
    if len(titles) != 1 or not norm(job.title) or not norm(job.company):
        raise ListingReview("Could not verify one job title and employer.")
    if norm(titles[0]) not in {norm(job.title), norm(f"{job.title} at {job.company}")}:
        raise ListingReview(f"title mismatch. Page shows {titles[0][:90]!r}.")
    text = norm(page.locator("body").inner_text())
    if f" {norm(job.company)} " not in f" {text} ":
        raise ListingReview("Employer mismatch.")


class Queued(Review):
    """A pending application must never be retried automatically."""


_UNDO = re.compile(r"^Undo(?:\s*[·•:–-]?\s*\d+:\d{2})?$", re.I)
_PENDING = re.compile(
    r"your application .{0,180}will be sent (?:in|within)\b", re.I
)


def _pending(page):
    return (
        page.get_by_role("button", name=_UNDO).count()
        or page.get_by_text(_UNDO).filter(visible=True).count()
        or _PENDING.search(" ".join(page.locator("body").inner_text().split()))
    )


def _check_prior(page):
    if _pending(page):
        raise ListingReview("Pending application or Undo timer visible. Check Wellfound Applied. Do not retry.")

    # A link to the general applications tab is not a job's status.
    # Treat visible standalone labels, disabled buttons and unclear cases
    # as reasons to stop. Do not infer that an application was confirmed.
    for item in page.get_by_text(_PREVIOUS).all():
        if not item.is_visible():
            continue
        nav_tab = item.evaluate("""el => {
          const link = el.closest('a[href]');
          if (!link || !link.closest('nav,[role="navigation"]')) return false;
          const dest = new URL(link.href, location.href);
          return dest.origin === location.origin &&
            /^\\/(?:jobs\\/)?(?:applications|applied)\\/?$/.test(dest.pathname) &&
            !dest.search && !dest.hash &&
            link.innerText.trim().toLowerCase() === 'applied';
        }""")
        if not nav_tab:
            raise ListingReview("Applied indicator visible. Check this role in Wellfound Applied. Do not retry.")
    if page.get_by_role("button", name=_PREVIOUS).count():
        raise ListingReview("Applied indicator visible. Check this role in Wellfound Applied. Do not retry.")


def _check_dialog(dialog):
    if (
        dialog.count() != 1
        or dialog.locator(
            "input:not([type=hidden]),select,[contenteditable=true],[role=combobox],"
            "[role=checkbox],[role=radio]"
        ).count()
    ):
        raise ListingReview("Extra questions or ambiguous form. Finish manually.")


def _inspect(page, job):
    """Read the listing only. Never open, fill or submit an application here."""
    if not re.fullmatch(r"https://wellfound\.com/jobs/\d+[-\w]*", job.url):
        raise ListingReview("Unsupported application URL.")
    response = page.goto(job.url, wait_until="domcontentloaded")
    if response is not None and response.status in (404, 410):
        raise ListingReview("Listing no longer available.")
    if response is not None and response.status >= 400:
        raise Review("Wellfound did not load the listing. Check access manually.")
    _verify_path(page, job)
    headings = page.locator("h1:visible")
    try:
        headings.first.wait_for(state="visible", timeout=10000)
    except PlaywrightTimeout:
        _verify_path(page, job)
        raise ListingReview("No visible title. Check the listing manually.")
    _verify_identity(page, job)
    _check_prior(page)
    if page.locator(_DIALOG).count():
        raise Review("A dialog is already open. Check your Wellfound account.")
    # Never click Apply on a recommendation, navigation link or external form.
    apply = page.get_by_role("button", name=re.compile("^Apply Now$", re.I))
    try:
        apply.first.wait_for(state="visible", timeout=3500)
    except PlaywrightTimeout:
        _verify_path(page, job)
        _check_prior(page)
        raise ListingReview("No supported Apply Now button.")
    eligible = []
    for button in apply.all():
        if not button.is_visible() or not button.is_enabled():
            continue
        if button.evaluate("""el => {
          if (el.closest('nav,aside,[role="navigation"],a[href]') ||
              (el.form && el.type === 'submit')) return false;
          const h = Array.from(document.querySelectorAll('h1')).find(h => h.getClientRects().length);
          if (!h) return false;
          let box = el.parentElement;
          while (box && !box.contains(h)) box = box.parentElement;
          if (!box) return false;
          const jobs = Array.from(box.querySelectorAll('a[href*="/jobs/"]'));
          return !jobs.some(a => {
            const path = new URL(a.href, location.href).pathname;
            return /^\\/jobs\\/\\d/.test(path) && path !== location.pathname;
          });
        }"""):
            eligible.append(button)
    if not eligible:
        raise ListingReview("No unambiguous Apply Now button for this role.")
    _verify_identity(page, job)
    _check_prior(page)
    return eligible[0]


def preview(page, job):
    """Return a status only, never a locator capable of clicking Apply."""
    _inspect(page, job)
    return "Apply Now visible. Listing check only. No application form opened."


def _result(page, job, allow_form):
    # A queued notice can appear on the company page after a redirect.
    # Never click Undo, video prompts, or another Apply button.
    deadline = time.monotonic() + 9
    while time.monotonic() < deadline:
        check(page)
        if _pending(page):
            raise Queued("Wellfound shows a pending application. Check Applied after the Undo timer ends. Do not retry.")
        _verify_path(page, job)
        receipt = page.get_by_text(_RECEIPT).filter(visible=True)
        if receipt.count() == 1:
            return receipt.first.inner_text()[:120]
        if allow_form and page.locator(_DIALOG).count() == 1:
            if page.locator(_DIALOG).locator("textarea:visible").count() == 1:
                return None
        page.wait_for_timeout(200)
    raise Review("No final confirmation after an application action. Check Wellfound Applied. Do not retry.")


def submit(page, job, note, before_send):
    # Compatibility with older callers. None always takes the read-only path.
    if before_send is None:
        return preview(page, job)
    if not callable(before_send) or not note.strip():
        raise Review("Live permission or saved introduction missing.")
    apply = _inspect(page, job)
    # Bind the existing element. A changed button must not be targeted again.
    button = apply.element_handle()
    if not button or not button.is_enabled() or not button.is_visible():
        raise ListingReview("Apply button changed.")
    _verify_identity(page, job)
    _check_prior(page)
    # The FIRST click can submit immediately, without a text form.
    # Commit the attempt before clicking so a crash cannot cause a retry.
    revalidate = before_send()
    _verify_identity(page, job)
    _check_prior(page)
    if button.inner_text().strip().lower() != "apply now":
        raise Review("The Apply button changed. Verify manually.")
    button.click()
    proof = _result(page, job, allow_form=True)
    if proof:
        return proof
    _verify_path(page, job)
    _check_prior(page)
    dialog = page.locator(_DIALOG)
    _check_dialog(dialog)
    field = dialog.locator("textarea:visible")
    if field.count() != 1 or not note.strip():
        raise ListingReview("A saved introduction and one note field are required.")
    label = field.evaluate(
        "e => [e.name,e.placeholder,e.getAttribute('aria-label'),...Array.from(e.labels||[]).map(l=>l.innerText)].join(' ')"
    )
    if not re.search(r"note|introduction|cover.?letter|message|interested|interest in", label, re.I):
        raise ListingReview("Check the application question manually.")
    message = note.replace("{role}", job.title).replace("{company}", job.company)
    field.fill(message)
    button = dialog.get_by_role("button", name=re.compile("^Send Application$", re.I))
    if button.count() != 1 or not button.is_enabled() or field.input_value() != message:
        raise ListingReview("Send button unavailable or introduction incomplete.")
    _verify_path(page, job)
    _check_dialog(dialog)
    _check_prior(page)
    if callable(revalidate):
        revalidate()
    _verify_path(page, job)
    _check_dialog(dialog)
    _check_prior(page)
    if field.input_value() != message:
        raise Review("Introduction changed. Verify manually.")
    button.click()
    return _result(page, job, allow_form=False)
