# Monitoring

Metrics go from the server to Grafana Cloud's free plan: dashboards, alerts, and 14 days of history. Nothing listens for the internet. The API serves its metrics on port 9464, which isn't published. Grafana Alloy collects them inside Docker's network and pushes them out over HTTPS.

```
api :9464 ─────────┐
node-exporter :9100 ┼─▶ Grafana Alloy ──HTTPS push──▶ Grafana Cloud: dashboards, alert rules ──▶ email
postgres-exporter ──┘         (every 30 s)

UptimeRobot ──HTTPS──▶ https://your-name.duckdns.org/api/v1/health   (checks from outside)
```

## What's measured

| Question | Metric |
|---|---|
| How many requests, and how many fail? | `ohq_http_requests_total{method, route, status}`. The route is the pattern, such as `/api/v1/courses/{course_id}`, not each id. |
| How fast? (p95 under 300 ms) | `ohq_http_request_duration_seconds` histogram, with a bucket edge at 0.3 s |
| How long is the line? | `ohq_queue_waiting{course}`, `ohq_queue_oldest_wait_seconds{course}`, `ohq_open_sessions` |
| How long do students wait? | `ohq_queue_wait_seconds` histogram, from joining to being called |
| Are live updates working? | `ohq_live_connections`, `ohq_live_listener_up` |
| Can people sign in? | `ohq_signin_emails_total{result="sent"\|"failed"}` |
| Database | `ohq_database_up` from the API; `pg_up`, connections and sizes from postgres_exporter |
| Server | CPU, memory and disk from node_exporter |
| Backups | `ohq_backup_last_success_timestamp_seconds`, written by `scripts/backup.sh` for node_exporter |

Measured locally, everything comes to about 2,800 series. The test fails above 5,000, a budget so that a new label can't quietly use up the free plan; check your stack's usage page against the plan's limits on [grafana.com/pricing](https://grafana.com/pricing/).

## Alerts

[`monitoring/alerts.yml`](../monitoring/alerts.yml). Each one has a test in [`alerts.test.yml`](../monitoring/alerts.test.yml) for when it fires and when it stays quiet.

| Alert | Fires when | Severity |
|---|---|---|
| AppDown | The API doesn't answer scrapes for 2 minutes | critical |
| NoMetrics | No metrics at all for 5 minutes (the server or Alloy is down) | critical |
| DatabaseDown | The API or postgres_exporter can't reach PostgreSQL for 2 minutes | critical |
| LiveUpdatesDown | The API stopped listening for queue changes for 2 minutes | critical |
| HighErrorRate | Over 5% of requests are 5xx for 5 minutes, at a request a minute or more | critical |
| SlowResponses | p95 response time over 300 ms for 10 minutes, at a request a minute or more | warning |
| SignInEmailsFailing | Any sign-in email failed in the last 15 minutes | critical |
| DiskAlmostFull | The disk is over 80% full for 15 minutes | warning |
| BackupMissed | No backup finished in 26 hours | critical |
| BackupNeverRan | The server has reported for 26 hours without any backup | critical |

The "a request a minute or more" floor keeps one student's failed retry at 3 AM from paging anyone.

## Setup

These steps are yours, because they need a Grafana Cloud account. Until they're done, the server runs without the monitoring containers.

1. **Make a free Grafana Cloud account** at [grafana.com](https://grafana.com/auth/sign-up/create-user) and a stack. A US region is closest to us-east-2.

2. **Find the Prometheus details:** in the Grafana Cloud portal, open your stack's Prometheus card. Note the **remote write URL** (ending in `/api/prom/push`) and the **username** (a number).

3. **Make a token for Alloy:** Cloud portal → Access Policies → create a policy with the `metrics:write` scope only, then add a token to it.

4. **Store all three in SSM**, where only the server reads them:

   ```bash
   aws ssm put-parameter --name /ohq/grafana_cloud_prometheus_url --type String --value "https://…/api/prom/push"
   aws ssm put-parameter --name /ohq/grafana_cloud_prometheus_user --type String --value "123456"
   printf 'Token: '; read -rs t; echo; aws ssm put-parameter --name /ohq/grafana_cloud_api_key --type SecureString --value "$t"; unset t
   ```

   Then run the Deploy workflow: it sees the settings and starts Alloy, node_exporter and postgres_exporter.

5. **Import the three dashboards:** in Grafana, Dashboards → New → Import. Upload each file from [`monitoring/dashboards/`](../monitoring/dashboards/) and pick your Prometheus data source:
   - `app-health.json`: is the API up, and how many requests fail or are slow
   - `queue.json`: students waiting, wait times, live connections, sign-in emails
   - `server.json`: CPU, memory, disk, the database and backups

   Each has links to the other two. To change a panel, edit `make.py` there and run it, rather than editing the JSON.

6. **Upload the alert rules** with mimirtool. Make a second token with the `rules:write` scope for this, so Alloy's token can't change alerts. Use the Prometheus URL from step 2 without `/api/prom/push`:

   ```bash
   printf 'Rules token: '; read -rs MIMIR_API_KEY; echo; export MIMIR_API_KEY
   docker run --rm -v "$PWD/monitoring:/m:ro" -e MIMIR_API_KEY grafana/mimirtool:3.2.7 rules load /m/alerts.yml \
     --address "https://prometheus-….grafana.net" --id 123456
   unset MIMIR_API_KEY
   ```

7. **Send alerts to your email:** in Grafana, Alerting → Contact points → add your email, then make it the default in Notification policies.

8. **Check from outside:** make a free [UptimeRobot](https://uptimerobot.com) HTTP monitor on `https://your-name.duckdns.org/api/v1/health`, every 5 minutes. It works even if the whole server, and so Alloy, is down.

## Every Sunday

The free plan keeps 14 days of data. Copy the week's numbers into [weekly-notes.md](weekly-notes.md):

- **Uptime:** UptimeRobot → your monitor → the last 7 days.
- **Response time:** in Grafana Explore, with the time range set to the last 7 days, run `histogram_quantile(0.95, sum by (le) (rate(ohq_http_request_duration_seconds_bucket[7d])))`.
- **Median wait:** the same, with `histogram_quantile(0.5, sum by (le) (rate(ohq_queue_wait_seconds_bucket[7d])))`.
- **Sessions run and students helped:** from the database, which keeps everything, so these can wait until week 17 if you prefer. `scripts/usage-report.sql` counts them ([how to run it](deploy.md#day-to-day)).

## How it's tested

- **pytest** (`backend/tests/test_metrics.py`) covers:
  - each metric counts what it should: route patterns not ids, refused cross-site requests, sent and failed emails starting at 0, queue length and oldest wait per course, wait time on each call, live connections, the database going away
  - metrics are served only on their own port; the API has no `/metrics`
- **promtool:** each alert fires when it should and stays quiet when it shouldn't. Five deliberate loosenings were each caught: the 300 ms line, the 80% disk, the 26-hour backup, the 5% error rate, and the traffic floor.
- **`monitoring/test.sh`**, in CI's Docker job, runs the real Alloy, node_exporter and postgres_exporter against the running app, with a local Prometheus standing in for Grafana Cloud. It checks:
  - every metric the alerts use arrives, including a backup's time through node_exporter
  - all 26 queries in the three dashboards run (CI also checks the JSON matches `make.py`)
  - all 10 alert rules load and evaluate, and none fires on a healthy app
  - the series count stays under budget
  - port 9464 isn't published, and nginx doesn't serve `/metrics`
- **`terraform test`** (`infra/aws/tests/firewall.tftest.hcl`, with a fake AWS provider): the firewall opens only 80 and 443, so ports 9464, 9100, 9187, 5432 and 22 stay closed to the internet. Adding a rule for 9464 makes it fail.
- **`deploy/test-install.sh`:** the deploy leaves monitoring off without the Grafana Cloud settings, and turns it on with them.
