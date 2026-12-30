# Run Auto-Applier while your computer is off

Use the clean source folder in this ZIP. The free-tier design uses Vercel for Flask and two scheduled requests, Supabase PostgreSQL for durable storage and optional Cloudflare Browser Run for Wellfound. No separate always-on worker, storage bucket or paid AI service is needed. Hosting is not activated by downloading the ZIP.

## 1. Prepare the project

Run Start-Windows.bat once to generate private random values in .env. Open it in Notepad. Do not upload .env to GitHub. Use a private repository containing the source files from this clean archive, including the templates, public/static, engine, requirements.txt, app.py, database.py, .python-version and vercel.json. Do not commit the old folder. The repository root should contain app.py directly.

If you prefer the GitHub web uploader, upload from a **freshly extracted second copy** of this ZIP before running it. The web uploader may include ignored files you select manually. Keep your generated .env on your own computer.

## 2. Create a Supabase Free project

1. Visit [Supabase](https://supabase.com/dashboard). Create a free project for personal use. Choose a nearby region and save the database password privately.
2. Select **Connect** and copy the PostgreSQL URI for the **transaction pooler**, normally port 6543. Replace the password placeholder. Encode reserved characters in the password portion of the URL or use a long random password of letters and numbers.
3. Use the full URI as DATABASE_URL. It is different from the Supabase web URL and publishable API key. The app uses encrypted database transport, disables prepared statement reuse, and creates its own auto_applier schema on first authenticated access. Keep that schema outside the exposed Data API schemas. The database role must be able to create the schema and tables on the first run.
4. A separate storage bucket is unnecessary. Encrypted resumes are stored directly in PostgreSQL with a 3 MB upload limit. A free project can pause after low activity. Check its status in Supabase if connections stop.

## 3. Deploy the dashboard

In [Vercel](https://vercel.com/new), import the private repository into a personal Hobby project. Choose the Flask framework if detection needs help. Select the folder containing app.py. Leave the build command and output directory at their defaults. Before the first deployment, add these server-side **Production** variables.

| Name | Value |
| --- | --- |
| DATABASE_URL | Supabase transaction pooler URI |
| DASHBOARD_PASSWORD | The generated dashboard password from .env |
| SECRET_KEY | The generated Flask session secret from .env |
| DATA_KEY | The generated Fernet key from .env, keeping the final equals sign |
| CRON_SECRET | The generated random schedule secret from .env |
| CF_ACCOUNT_ID | Optional Cloudflare account ID, needed only for the cloud browser |
| CF_API_TOKEN | Optional Cloudflare browser token, needed only for the cloud browser |

Copy each value without its variable name or quotation marks. Never use a public client prefix. Keep the deployment secrets in a password manager. Avoid using production secrets on preview deployments. The app fails closed on Vercel if required credentials are missing.

Deploy and open the production URL. Sign in, upload your resume, add the starter sources, review Settings and run **Scan now**. This creates a new cloud workspace. Your local SQLite data does not sync into it. A successful local test does not establish that the deployment can reach each job site.

## 4. Enable optional browser automation

1. In your [Cloudflare dashboard](https://dash.cloudflare.com/), check that Browser Run is available on your free plan. Copy the account ID. Create a scoped API token with Browser Run Edit or Browser Rendering Edit permission for that account only. If you are prompted to purchase a plan, leave the browser integration disabled.
2. Set CF_ACCOUNT_ID and CF_API_TOKEN in Vercel's Production environment, then redeploy. Check that the dashboard shows Cloudflare. This indicates configuration, not a verified connection.
3. Follow the Wellfound setup in [README.md](README.md). Start with **Check form without sending**. This is the first authenticated test on your account. If it encounters a challenge or cannot identify the form, keep live mode off and finish manually. Do not enter your LinkedIn or Indeed credentials.
4. Enable live submissions only once the profile, note, eligible jobs and account are correct. Cloudflare runs the browser using your Wellfound credentials. Job-board verification checks or changed markup can prevent the cloud browser from proceeding.

## 5. Enable and verify scheduling

After deploying to production, check **Cron Jobs** in Vercel. The two schedules are already declared in vercel.json. The endpoints accept the bearer secret sent by Vercel. Opening them directly in a browser should give HTTP 401.

| Route | UTC target | India target | Required switch |
| --- | --- | --- | --- |
| /cron/scan | 03:30 | 9 am | Daily scan |
| /cron/report | 15:30 | 9 pm | Evening email |

Hobby schedule timing is approximate. Each route runs at most once per day on this schedule. The app also checks for overlap and suppresses repeat automatic reports. The morning run only submits applications when both global live mode and the individual source are enabled. To change the targets, edit the UTC schedules in vercel.json and redeploy.

Configure Gmail in Settings, send a test to yourself and check delivery. If a test fails, check Gmail app password eligibility and network connectivity from your deployment. Check the Overview timestamp and source results after the first scheduled scan and check your inbox after the evening run. When changing production environment variables, redeploy before testing.

## Cost and operating limits

Use the free plans for personal use. Check the current terms and quotas before enabling services, and keep paid upgrades disabled. Cloudflare's free browser allowance is limited. The app limits browser batches to one a day plus one optional no-send check and stops starting additional applications after its browser time budget. Other usage on the same account counts toward the same quota. Vercel, Gmail and the job boards can delay or block requests. The app does not guarantee timed delivery, continuous availability or any number of applications.

## Reference links

- [Vercel Flask deployment](https://vercel.com/docs/frameworks/backend/flask)
- [Vercel cron limits](https://vercel.com/docs/cron-jobs/usage-and-pricing) and [schedule authentication](https://vercel.com/docs/cron-jobs/manage-cron-jobs)
- [Supabase free plan](https://supabase.com/pricing) and [SQLAlchemy connection](https://supabase.com/kb/troubleshooting/using-sqlalchemy-with-supabase-FUqebT)
- [Cloudflare browser connection](https://developers.cloudflare.com/browser-run/cdp/playwright/) and [limits](https://developers.cloudflare.com/browser-run/limits/)
- [Wellfound application steps](https://help.wellfound.com/article/769-how-do-i-apply-to-a-job)

