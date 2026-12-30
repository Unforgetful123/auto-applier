# Release verification

## Completed checks

- Parsed both the PDF and DOCX supplied in the original archive. The skills lists included React Native, JavaScript, TypeScript and Node.js.
- Ran a read-only scan through the app with the supplied PDF and starter preferences. Wellfound returned 26 records, the Razorpay Greenhouse board returned 24, and PostHog on Ashby returned 11. One job scored Ready, one went to review, and 59 were skipped. These counts describe the test run. Availability and results change. No employer was contacted.
- Tested all five dashboard pages at 1366 and 375 pixels wide in headless Chromium. Signed in, added sources, uploaded a DOCX, saved settings and recorded a manual job.
- Exercised the Wellfound adapter against controlled pages in a real Chromium browser. The extra-question flow stopped, the no-send check left the button untouched, and a supported note form generated exactly one simulated click and a recognized receipt. An interrupted submission retained its uncertain status in a separate test.
- Verified SQLite operations and checked schema creation, source writes, report reading and duplicate-run locking against a temporary local PostgreSQL server.
- Nine regression tests passed covering authentication, CSRF, credential encryption, upload handling, matching, normalized duplicate detection, filters, report delivery logic with a fake SMTP server, source validation, interrupted submissions and concurrency.
- Confirmed package dependency resolution on Linux with Python 3.12.

## Still needs the owner's environment

The Windows batch launcher was reviewed on Linux. It has not been executed on Windows. Neither a production Vercel deployment nor a hosted Supabase or Cloudflare connection was available for this run. Gmail delivery, inbox access and authenticated Wellfound behavior require your own accounts. No live Wellfound sign-in or application was attempted. The public Wellfound login and listing pages were inspected without using stored credentials.

Use Scan now, then Check form without sending. Verify the introduction, account and profile before enabling real submissions. An unrecognized confirmation always needs manual review. No other platform has an unattended submission adapter in this release.
