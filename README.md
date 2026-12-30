# Auto-Applier 2

A private job search dashboard for one person. Run it on Windows, or follow [DEPLOY.md](DEPLOY.md) for unattended cloud runs. Your original database, passwords, encryption key and resume files are excluded. This starts a clean workspace. The two example.com entries in the previous database were simulations.

## First run on Windows

1. Extract the entire archive to a new folder. Use 64-bit [Python 3.12](https://www.python.org/downloads/windows/). Include the Python launcher when installing Python.
2. Double-click **Start-Windows.bat**. The first launch installs dependencies, creates a private .env and opens it in Notepad. Leave the command window running.
3. Open [127.0.0.1:5000](http://127.0.0.1:5000). Sign in using the characters after DASHBOARD_PASSWORD= in .env. To find it again use Notepad to open .env in the project folder.
4. Select **Upload resume**. Use your own PDF or DOCX. Check the extracted skills and edit them if needed. Upload additional versions and select one per source if desired.
5. In **Job sources**, choose **Add starter sources**. Edit or remove any you do not want. In **Settings**, review the starter filters and click **Save settings**.
6. Use **Scan now**. This action only finds and scores jobs, even if live mode is enabled. Check **Job sources** for network errors and **Reports** for the results. Open the job title to view it on the original site.
7. Start with live submissions off. For previewing the Wellfound application form and enabling automatic submissions, follow the browser section below.

If the first launch fails, open PowerShell inside the extracted folder and run each line separately.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe setup_local.py
notepad .env
.\.venv\Scripts\python.exe app.py
```

To start on Linux or macOS, create a Python 3.12 virtual environment, activate it, then run `python -m pip install -r requirements.txt`, `python setup_local.py` and `python app.py`. Use port 5000 on localhost. The local app is deliberately bound to your computer.

## What each source does

| Source | How it works | Submission |
| --- | --- | --- |
| Wellfound | Public role and location pages, with up to five detailed checks per source per scan | Experimental browser flow for a single note and Send Application |
| Greenhouse, Lever, Ashby | Public company boards, up to 350 published listings per board | Open the employer form yourself |
| LinkedIn, Indeed, Cutshort, Jobgether, Glassdoor | Direct job links from selected Gmail alerts or manual entry | Apply on the original site |
| Other | Save a site link and enter jobs in Reports | Manual |

The starter set uses a Wellfound React search for India, Razorpay's Greenhouse board, PostHog's Ashby board and five alert sources. You can add a Lever board with a URL such as https://jobs.lever.co/porter. Board URLs must point at the employer's board root. The app cannot search all companies on an applicant tracking platform by adding its homepage. For a different site called JobTogether, use Other and enter the actual URL. Jobgether is a separate service.

## How matching works

The starter titles target frontend, React, React Native, Node.js and full-stack roles. Defaults assume two years of experience, remote roles open to India or worldwide and local roles in Mumbai or Navi Mumbai. Scores award 35 points for a role phrase, 25 for an eligible remote region or 20 for a local city, and 10 per overlapping skill up to 40. A score is a ranking aid. It does not predict a hiring decision.

The default threshold is 70. Full-time work is required for live mode. The optional salary floor uses advertised annual INR, before deductions. It defaults to zero because a take-home target cannot reliably be converted to a gross offer. An unknown or overlapping salary goes to review when a floor is set. Check your settings before enabling live mode. Matching uses text rules and can miss wording or geographic restrictions.

Only a freshly checked Wellfound direct posting with a date in the past 30 days, matching criteria, and supported application form can be sent. The app associates the selected resume with matching. **Wellfound sends the profile and resume already saved on Wellfound.** Upload the same resume there before going live. The browser does not replace that profile or upload your local PDF to arbitrary sites.

## Browser setup and first live run

Public scans work without a browser token. For a local test, add LOCAL_BROWSER=1 to .env, run the following command and restart the app.

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

For cloud browsing use the two Cloudflare variables in [DEPLOY.md](DEPLOY.md). The cloud account takes precedence if both options are present.

1. Verify your Wellfound profile, resume and login directly on the site. Only the email/password flow is implemented. Save your own email and password in **Job sources → Edit** for the Wellfound search. Credentials are encrypted with DATA_KEY. Use an account and flow where you are allowed to automate.
2. Save your introduction in **Settings**. You can use {role} and {company}. Check the wording yourself. No generated answers are submitted.
3. Run **Scan now**. With a Ready job, use **Job sources → Check form without sending**. This opens the highest-scoring Ready job, attempts sign-in and fills the note. It stops before the send action. A failed check is a reason to keep live mode off. One form check is allowed per IST day.
4. Enable automatic applications on one Wellfound source. Under **Settings**, set the daily cap to 1 for the first run and enable live submissions. A manual **Run live batch** on Overview can now submit applications. To automate it, also enable the morning scan and configure scheduling. One browser batch per IST day is allowed, including manual runs. The default limit is two attempts, maximum five. An interrupted batch may use the day's opportunity.
5. Verify your first live result in the Wellfound Applications tab. Switch off live submissions whenever you want to return to preview mode.

Verification prompts, social sign-in, ambiguous forms, changed pages and extra questions require manual attention. The app never solves login challenges. It stops the batch on uncertainty. A blocked sign-in appears in source activity. A listing with an unsupported form can stay in the manual queue.

## Reports and Gmail

Under **Settings**, enter Gmail and a [Google app password](https://myaccount.google.com/apppasswords). Enable two-step verification first if needed. Save and click **Send test using saved settings**. If no app password is available or the network blocks mail, leave mail features off and use Reports and CSV. Gmail credentials grant mailbox access. Consider a dedicated job-search mailbox.

For alerts, create the Gmail label **AutoApplier** at the top level. Set up job alerts on the individual sites, then use Gmail filters to apply this label only to those alerts. Enable alert reading in Settings. Scans look at the last 12 labelled messages in read-only mode. Direct HTML job links are supported. Redirect trackers, plain-text mail and changed templates may require manual entry. Add those jobs from Reports. Imported alerts are for manual review only.

The evening report includes jobs updated that day in India time, with up to 30 entries per status. Reports include confirmed site receipts separately from manual updates, skipped jobs and unresolved attempts. Use date, title, company, source and status filters or export the filtered CSV. Match details show the reason and manual controls. A submission with no recognized receipt stays in **Verify submission**. Check Wellfound directly and mark it manually. An attempted job is never automatically retried. Duplicates are detected using normalized URLs and job IDs, so a repost with a different ID can still appear.

## Running on a schedule

Cloud deployment is covered in [DEPLOY.md](DEPLOY.md). For Windows only, leave a second PowerShell window running the command below. It checks once a minute. The local scan runs once from 9 am to before 8 pm IST and the email runs from 9 pm until midnight. The relevant Settings switches must be on. The computer must stay awake. Do not use both schedulers on the same database.

```powershell
.\.venv\Scripts\python.exe scheduler.py
```

## Privacy, backup and maintenance

Keep .env and data/workspace.db private and backed up separately. Changing DATA_KEY makes old credentials and resumes unreadable. Keep the old ZIP private too. It contained stored passwords and the key that unlocks them. Consider changing those passwords if the original archive was shared. This release does not import legacy credentials. The local database is separate from any cloud deployment.

The app runs as a single private owner. It requires a strong random dashboard password. Avoid publishing .env, your resume or data directory. Scanning uses bounded batches. An occasional HTTP error, expired listing or changed site can require a later scan. If package installation was interrupted, rerun the launcher. If requirements change, reinstall using the PowerShell commands above.

## Verification

Run `python -m unittest discover -s tests -v` from the app directory. For UI tests, install Chromium with Playwright, then run `python tests/browser_check.py`. The latter uses synthetic jobs and intercepted pages. It sends no real applications. See [TESTED.md](TESTED.md) for the checks and remaining limits.
