# Scheduled operations

The local macOS launchd job runs at 20:00 **in the Mac's time zone**. Set the
Mac's time zone to Asia/Kuala_Lumpur (another Malaysian time zone with the same
offset also works). The Mac must be powered on, the user logged in and PostgreSQL
available. The API and Streamlit dashboard are checked only if they are running.
If the Mac is asleep on battery at 20:00, the run waits and starts once the Mac
is properly awake. On AC power it asks macOS to stay awake and runs then. Closing
the lid on battery mid-run still pauses it. A powered-off or logged-out Mac may
miss the job.
This is intended for development, not an always-on production scheduler.
The current Resend delivery and sender-domain DNS setup are configured and
working. Reverify delivery after changing the sender, domain, DNS records, or
Resend configuration.

## Configure and install

1. Complete the database, virtual environment, and geography setup in
   the [README](../README.md). The scheduled refresh downloads the Kaggle archive
   only when `SKIP_KAGGLE_REFRESH=false`, which also needs Kaggle access.
2. Set the database variables and the following in `pipeline/.env`. Configure
   a Resend API key and a verified sender domain/address.
   Never commit the file. Restrict its permissions with `chmod 600 pipeline/.env`.

   ```dotenv
   RESEND_API_KEY=re_your_api_key
   EMAIL_FROM=Cakna ETL <alerts@send.cakna.dev>
   EMAIL_TO=recipient@example.com
   DASHBOARD_API_URL=http://127.0.0.1:8000
   DASHBOARD_URL=http://127.0.0.1:8501
   PG_DUMP=/absolute/path/to/pg_dump
   PG_RESTORE=/absolute/path/to/pg_restore
   ```

   Optional refresh settings:

   ```dotenv
   SKIP_KAGGLE_REFRESH=true
   HEADCOUNT_SYNC_ENABLED=false
   HEADCOUNT_SYNC_MAX_RECORDS=100
   ```

   The Kaggle step is skipped unless `SKIP_KAGGLE_REFRESH=false`. Set
   `HEADCOUNT_SYNC_ENABLED=true` to run a Headcount update poll after it.
   Headcount polling is off by default. Both flags accept `true`/`false`, `1`/`0`,
   `yes`/`no`, or `on`/`off` (case-insensitive). When enabled,
   `HEADCOUNT_SYNC_MAX_RECORDS` defaults to 100 and must be an integer from
   1 through 1000. It limits requested record capacity, not charges; retries
   and other API usage can cost extra. Both sources can be enabled or skipped
   independently; GeoJSON export and health checks still run.

   Keep it off on a Mac while the GitHub
   [weekly sync](neon.md#scheduled-headcount-sync-headcount-syncyml) updates Neon, or
   both use HeadcountLabs quota for the same jobs.

   With Headcount enabled, the run also checks once a week for saved jobs that
   Headcount no longer lists and marks them closed, and reopens ones it lists
   again. It fails if an import is running or if its database lock is lost. It spends about one record
   per currently listed job. Each run confirms at most 500 missing jobs, picked at
   random, and leaves any others for a later week. A failed check changes nothing and is retried on
   the next run. The last success is the modified time of
   `logs/headcount-closed-check.done`; delete that file to check again sooner.

   Before enabling scheduled Headcount polling, configure
   `HEADCOUNTLABS_API_KEY`, complete a baseline and initialize the poller
   checkpoint with a manual `--since` run as described in the
   [ETL guide](etl-pipeline.md#headcount-filtered-update-polling). The
   scheduled command does not provide `--since` and fails without a checkpoint.

   To also back up Neon, set `NEON_PG_BIN` to a folder with `pg_dump` and
   `pg_restore` at least as new as Neon's PostgreSQL version. The address comes
   from `DATABASE_URL_UNPOOLED` in the project's `.env.local`.

   ```dotenv
   NEON_PG_BIN=/opt/homebrew/opt/libpq/bin
   ```

   Install PostgreSQL client tools compatible with the database server. Use
   `command -v pg_dump` and `command -v pg_restore` to locate them. Email
   contains counts, errors and the local backup path; choose the recipient
   accordingly.
3. From `pipeline/`, install the schedule:

   ```bash
   venv/bin/python -m operations.install_schedule
   launchctl print gui/$(id -u)/local.malaysia-tech-jobs.pipeline
   ```

   Installation validates required configuration and tool paths, but does not
   send email or run the pipeline. To test the entire process immediately,
   with all services running, run `venv/bin/python -m operations.scheduled_run`.
   **This is a real refresh**, not a dry run. Verify both the email and logs.
   After changing tool paths, uninstall and reinstall the job.

## Behavior and recovery

### Failure and recovery flow

This flow describes the local macOS scheduled runner. Recovery and restore
are manual; the runner does not restore a backup automatically.

```mermaid
flowchart TD
    Start["Scheduled run"] --> Lock{"Acquire local lock?"}
    Lock -- No --> Report["Report failure"]
    Lock -- Yes --> Setup["Validate configuration and count records"]
    Setup --> Backup["Create backup and check archive listing"]
    Backup --> Refresh["Run enabled refreshes and export GeoJSON"]
    Setup -. "failure" .-> Neon
    Backup -. "failure: stop refresh" .-> Neon
    Refresh --> Neon["Back up Neon if due this week"]
    Refresh -. "failure" .-> Neon
    Neon --> Checks["Check counts and running services"]
    Checks --> Prune["Prune old backups"]
    Prune --> Result{"Any errors?"}
    Result -- No --> Send["Print status and send email"]
    Result -- Yes --> Report
    Report --> Send
    Send -. "email failure" .-> Logs["Inspect local logs and exit status"]
    Report -. "investigate" .-> Logs
    Logs --> Restore["If needed, test restore into a separate database"]
```

An archive listing is not a test restore. A failed refresh can still be
followed by health checks, and backup pruning or email delivery can also fail.

- The runner prevents overlapping **scheduled** runs on this checkout with a
  local lock. It does not lock out manual runs, other checkouts or other
  writers; stop those before a scheduled refresh.
- It backs up only the `DB_*` database, so the run stops if `DATABASE_URL` or
  `DATABASE_URL_UNPOOLED` is set.
- It creates a private PostgreSQL custom-format dump in `data/backups/`, then
  checks its archive table of contents with `pg_restore --list`. A backup
  failure stops the refresh. This check is not a test restore; periodically
  restore into a separate database and verify it. For example, after creating
  an empty test database with PostGIS available, use
  `pg_restore --no-owner --dbname=restore_test /path/to/backup.dump` with
  appropriate PostgreSQL connection settings. Do not restore over live data.
- With `NEON_PG_BIN` set, the first run each week from Monday 20:00 also saves Neon to
  `data/backups/scheduled-neon-*.dump`, because Neon changes only on Mondays and
  each backup uses its transfer allowance. A failure is reported and retried on
  the next run, without stopping the local refresh. To restore one, see
  [Neon setup](neon.md#restoring-a-backup-to-a-neon-branch).
- A dump that takes more than 30 minutes is stopped and reported as a failure.
- After the refresh, it regenerates dashboard GeoJSON, reports raw and
  normalized job counts and pending raw records, checks API `/health` and
  `/api/dashboard`, and checks Streamlit `/_stcore/health`. The API's integer
  total must not exceed the database job count; it may be lower because the
  dashboard filters listings. These checks do not prove that the rendered UI works.
- A service that refuses connections is reported as not running and does not
  fail the run. A running service that is unhealthy, times out or returns bad
  data does.
- Zero jobs, any pending records, a failed step, an unhealthy service, or a
  Resend delivery failure makes the process exit nonzero. Results are emailed
  for both success and failure. If Resend itself fails, only the local logs and
  exit status report that failure; arrange independent monitoring if alerts
  must be guaranteed.
- After every run, successful or not, scheduled backups older than 14 days are
  deleted, except the three newest of each kind (local and Neon). Manual dumps in
  the same folder are never touched. Copy backups off the machine if needed.
- Failed emails are retried twice, after 30 and 120 seconds.
- Review `logs/scheduled-pipeline.log` and
  `logs/scheduled-pipeline-error.log`; pipeline steps also log to
  `pipeline/logs/pipeline.log`. launchd does not rotate these files.

To disable the job:

```bash
launchctl bootout gui/$(id -u)/local.malaysia-tech-jobs.pipeline
rm ~/Library/LaunchAgents/local.malaysia-tech-jobs.pipeline.plist
```
