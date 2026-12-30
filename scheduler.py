"""Optional local scheduler. Cloud deployment uses Vercel instead."""

import time

from app import app, cloud, init
from database import now, prefs
from engine.scanner import acquire, scan, send_report

if __name__ == "__main__":
    if cloud:
        raise SystemExit("Use Vercel Cron in production.")
    with app.app_context():
        init()
    print("Local scheduler active. Times use IST.", flush=True)
    while True:
        try:
            with app.app_context():
                p = prefs()
                if (
                    p.scheduled
                    and 9 <= now().hour < 20
                    and acquire("local-" + str(now().date()), 90000)
                ):
                    print(scan(live=True), flush=True)
                if p.reports and now().hour >= 21:
                    send_report()
        except Exception as e:
            print("Scheduler error", type(e).__name__, flush=True)
        time.sleep(60)
