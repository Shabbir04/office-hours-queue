# Office Hours Queue

A live queue for university office hours. Students join from their phone with a topic and see their spot in line. TAs see who is next and call them in order, whether the student is in the room or on Zoom.

**Status:** first live at **https://officehours-luc.duckdns.org** on December 18, 2026, with no real users yet. The pilot with a Loyola University Chicago course is planned for February 2027. Until then the server may be paused to save AWS credits, so the link may not load.

## Stack

- **Front end:** React and TypeScript (Vite)
- **Back end:** FastAPI (Python), with WebSockets for live updates
- **Database:** PostgreSQL, with Alembic migrations
- **Tests:** pytest, Vitest, Playwright
- **Delivery:** Docker Compose, GitHub Actions, AWS (EC2, S3, ECR, SSM) managed with Terraform, nginx with Let's Encrypt
- **Monitoring:** Prometheus metrics, Grafana Alloy, node_exporter and postgres_exporter, into Grafana Cloud
- **Kubernetes practice:** a Helm chart, tested on a kind cluster in CI

## Results so far

What's been measured up to now. The usage numbers (students served, sessions run, wait times, uptime during office hours) start with the pilot; [`scripts/usage-report.sql`](scripts/usage-report.sql) pulls them from the database, and [docs/weekly-notes.md](docs/weekly-notes.md) keeps the weekly ones from Grafana.

| | Result |
|---|---|
| Live | Over HTTPS (Let's Encrypt) since December 18, 2026. Every merge to `main` since then has deployed by itself through GitHub Actions, and each deploy checks that the live site runs the new version |
| Tests | 299 back-end tests (pytest, against PostgreSQL, on Python 3.13 and 3.15), 68 front-end tests (Vitest), and 3 end-to-end tests (Playwright) run over HTTP, over HTTPS and on Kubernetes |
| Role rules | Every endpoint checked for 5 kinds of people: 24 endpoints, 120 cases |
| Load test | 200 students in one queue for 3 minutes: 0 of 12,403 requests failed, joining took 34 ms at the 95th percentile, and the line moved on every page within 0.33 s ([details](loadtest/README.md)). Measured on a Mac, not on the server |
| Security scans | pip-audit and npm audit find no known vulnerabilities, and Trivy finds no high or critical vulnerability with a fix in either image |
| Backups | Nightly to S3, and before every deploy. The first restore drill passed: all 8 tables matched the live database |
| Cost | About $20.50 a month, paid from AWS credits (the estimate is in [docs/deploy.md](docs/deploy.md)) |

## How it works

```mermaid
flowchart LR
    phone["Students and TAs<br/>(phone or laptop)"] -- HTTPS --> proxy
    subgraph server ["One EC2 server (t3.small)"]
        proxy["nginx on the server<br/>HTTPS, sign-in limit"] --> web
        subgraph compose ["Docker Compose"]
            web["web: nginx<br/>the React page, /api proxy"] -- "/api and the live WebSocket" --> api["api: FastAPI"]
            api -- "SQL, and NOTIFY<br/>when a queue changes" --> db[("PostgreSQL")]
            db -. "LISTEN" .-> api
            alloy["Grafana Alloy"]
        end
    end
    api -- "sign-in links (SMTP)" --> gmail["Gmail"]
    db -. "nightly pg_dump" .-> s3[("S3 backups")]
    alloy -. "metrics and logs" .-> grafana["Grafana Cloud<br/>dashboards, alerts"]
```

When a student joins the line:

1. The page sends `POST /api/v1/sessions/{id}/entries`.
2. The API adds the row, and in the same transaction sends a PostgreSQL `NOTIFY` with the course's id.
3. Once the transaction commits, PostgreSQL passes the notice to the one connection in each API process that `LISTEN`s.
4. That process wakes every WebSocket watching the course. Each reads the course again as its person may see it (TAs get the whole line, a student only their own spot) and sends the whole state. At most 4 read at once.
5. Every open page shows the new line, usually within a fraction of a second ([load test](loadtest/README.md)).

## Run everything with Docker

Needs Docker with Compose. One command starts the database (PostgreSQL), the API and the web page.

```bash
cp .env.example .env                # once, then set POSTGRES_PASSWORD in .env
docker compose up --build           # start everything; Ctrl-C stops it
```

Then open http://localhost:8080. nginx serves the web page and passes `/api/...` requests to the API, so the API is at http://localhost:8080/api/v1/health. The API runs the database migrations each time it starts. The database listens on `localhost:5432`, reachable only from this computer.

- `docker compose up --build --detach` starts everything in the background.
- `docker compose down` stops it and keeps the database's data.
- `docker compose down --volumes` also deletes the data.
- `scripts/smoke-test.sh` checks the running stack from outside, including a full sign-in.

### Signing in on your laptop

Sign-in emails go to Mailpit, a local inbox, at http://localhost:8025 (it starts because `.env` has `COMPOSE_PROFILES=dev`). Ask for a link on the sign-in page with any `@luc.edu` address, then open the email in Mailpit and click the link. No real email is sent.

### Sending real email (Gmail)

The live server sends sign-in links from a Gmail account made for the project. Turn on 2-Step Verification for that account, create an [app password](https://myaccount.google.com/apppasswords), and set these in the server's `.env`:

```bash
APP_URL=https://your-name.duckdns.org
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-project-address@gmail.com
SMTP_PASSWORD=the-16-letter-app-password
MAIL_FROM=Office Hours Queue <your-project-address@gmail.com>
```

Leave `COMPOSE_PROFILES` out on the server, so Mailpit doesn't run there. Send a test link to your own luc.edu inbox and check it doesn't land in spam.

The database takes its password from `.env` the first time it starts. Changing `.env` later doesn't change the database's password unless you also delete the data with `docker compose down --volumes`. So if the API stops at startup and `docker compose logs api` says `password authentication failed`, the database was made with an older password: put that one back in `.env`, or delete the data.

## Run the back end locally

Needs Python 3.13 or newer.

```bash
docker compose up --detach db           # the tests need PostgreSQL (see above)
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest                                  # run the tests
ruff check . && ruff format --check .   # lint and formatting
uvicorn app.main:app --reload           # start the API on http://127.0.0.1:8000
```

The interactive API docs are at http://127.0.0.1:8000/docs. Most endpoints need the database: start uvicorn with `DATABASE_URL` set as shown under [Database migrations](#database-migrations). Without `SMTP_HOST`, sign-in emails are written to the API's log, so you can copy the link from there.

The tests build their own database, `office_hours_test`, on the Docker Compose PostgreSQL, using the password in `.env`. They wipe it each run and never touch the `office_hours` database. To use another PostgreSQL, set `TEST_DATABASE_URL`; the database name must end in `_test`.

### Database migrations

The tables are defined in [`backend/app/models.py`](backend/app/models.py) and created by Alembic migrations in [`backend/migrations/versions`](backend/migrations/versions). Alembic reads the database address from `DATABASE_URL`:

```bash
cd backend
export DATABASE_URL="postgresql+psycopg://office_hours:$(grep '^POSTGRES_PASSWORD=' ../.env | cut -d= -f2-)@localhost:5432/office_hours"
alembic upgrade head                                   # create or update the tables
alembic revision --autogenerate -m "describe change"   # after changing models.py
```

Read every generated migration before committing it. A test fails if `models.py` and the migrations don't match.

## Run the front end locally

Needs Node.js 22.22+, 24.15+ or 26+ (tested on 26).

```bash
cd frontend
npm install
npm test           # run the tests
npm run lint       # lint
npm run build      # type check and production build
npm run dev        # start the app on http://localhost:5173
```

`npm run dev` sends `/api` requests and the live queue to uvicorn on port 8000. Start uvicorn with `APP_URL=http://localhost:5173`, so it accepts changes sent from that page, and sign-in links point there.

### End-to-end tests

Playwright drives two real browser windows, a TA and a student, against the whole app in Docker: sign in with links read from Mailpit, create a course, open office hours, join with the keyboard only, call, mark helped. Both windows must update without reloading, and axe must find no WCAG 2.1 AA problems on any screen. A second test cuts the student's live connection, calls them meanwhile, and checks the page reconnects and catches up. A third checks the error screens: a page that doesn't exist, a join link with no course, and an API that can't be reached.

```bash
docker compose up --build --detach --wait
cd frontend
npx playwright install chromium   # once
npm run e2e
```

## Continuous integration

GitHub Actions runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml) on every pull request and every push to `main`:

- **Back end:** pip-audit for known vulnerabilities in the installed packages, ruff lint and formatting, then pytest against a PostgreSQL 19 container, then the migrations down and up again, on Python 3.13 and 3.15.
- **Front end:** `npm audit` (fails on high or critical), oxlint, Vitest, then the type check and production build.
- **Docker Compose:** builds the images on the newest base images, scans them with Trivy (`scripts/scan-images.sh`, which fails on any high or critical vulnerability with a fix), starts the containers, then runs `scripts/smoke-test.sh`: the web page, the API through nginx, the migrations, and a real magic-link sign-in read from Mailpit. Then `scripts/test-api-moves.sh` replaces the API with a container at a new address, as a deploy can, and checks nginx reaches it as soon as it's up. Then it runs the Playwright tests in Chromium. Next it backs up the database, restores the backup into a scratch database and then over the live one, and runs the Playwright tests again through the server's HTTPS nginx config, then checks its limit on sign-in links per client (`deploy/test-sign-in-limit.sh`). Last, `monitoring/test.sh` runs the monitoring containers with a local Prometheus in place of Grafana Cloud. A failed run keeps the Playwright report and traces as an artifact for 7 days.
- **Terraform, monitoring config and shell scripts:** `terraform fmt` and `validate`, `terraform test` (only ports 80 and 443 are open to the internet), tflint with the AWS rules, shellcheck, promtool tests for every alert, a check that the dashboards match `monitoring/dashboards/make.py`, the Alloy config's format, and a rehearsal of the server's install script in Ubuntu 24.04.
- **Kubernetes:** makes a kind cluster, installs the Helm chart with Traefik as the ingress controller, runs the Playwright tests through the Ingress, replaces the database pod and checks the data survived, then runs Playwright again. See [docs/kubernetes.md](docs/kubernetes.md).
- **Deploy:** on pushes to `main`, after every other job passes, [`deploy.yml`](.github/workflows/deploy.yml) builds the images, installs them on the AWS server, and checks that the live site reports the new version. The one-time AWS setup is in [docs/deploy.md](docs/deploy.md).

## Deploying

The live server is one EC2 instance made by Terraform ([`infra/`](infra)). Every merge to `main` deploys to it through GitHub Actions, with no AWS keys stored in GitHub. Nightly backups go to S3. [docs/deploy.md](docs/deploy.md) has the one-time setup, costs, rollbacks, restores and how it's tested.

### Why one server, not Kubernetes

The app also runs on Kubernetes from a Helm chart (`scripts/kind-up.sh` starts it on a local kind cluster), but the live app stays on one server. One course doesn't need more. An EKS control plane alone would cost about $73 a month, against a $0 budget, and running Kubernetes on the same 2 GB server would take memory from the app. The risks one server has are covered by nightly backups, Terraform that rebuilds it, and an outside uptime check. With several courses, or a need for deploys with no break at all, the chart is the starting point: live updates already work with any number of API processes. [docs/kubernetes.md](docs/kubernetes.md) has the details.

## Load test

[Locust](https://locust.io) plays 200 students with the course page open in one queue, and a TA calling the next student every 3 seconds ([loadtest/](loadtest/README.md)). The first run broke: after each change, all 200 pages re-read the course at once and took every database connection. A quarter of requests failed, and joining the line took up to 2.5 minutes. Now at most 4 pages read at once. The second run had no failures; joining took 34 ms at the 95th percentile, and every page showed the line moving within 0.33 s.

## Design decisions

**Sign in with an emailed link, for luc.edu addresses only.** There are no passwords to store or leak, and every student already has a luc.edu inbox. The token is after the `#` in the link, so it never reaches server logs, and the page sends it with a POST when the person presses Sign in, so mail scanners that open every link can't use it up. Links and session cookies are stored only as SHA-256 hashes. *Cost:* sign-in depends on the email arriving ([known issues](docs/known-issues.md#security)). Loyola single sign-on isn't in version 1.

**Live updates go through PostgreSQL, not Redis or polling.** `NOTIFY` is part of the transaction, so a page never hears about a change that was rolled back, and it works with any number of API processes, with no extra service to run. Each update sends the whole state, not a diff, so a page that reconnects is right with its first message. *Cost:* every open page reads the course again after each change; the load test found the limit and the fix.

**The page and the API share one address.** nginx serves the page and passes `/api` on, so there's no CORS to set up. The session cookie is HttpOnly and SameSite=Lax, and the API refuses changes whose `Origin` is another website, WebSockets included.

**One server, not Kubernetes.** One course doesn't need more, and the budget is $0 ([why](#why-one-server-not-kubernetes)). The Helm chart is tested in CI for when it does.

**No SSH and no stored AWS keys.** Port 22 is closed. GitHub Actions signs in to AWS with its OIDC token, and deploys with SSM Run Command. The Gmail app password and the Grafana Cloud settings live in SSM Parameter Store, where only the server can read them.

**Tests run against the real thing.** pytest uses PostgreSQL, not SQLite. The server's nginx configs are tested on nginx 1.24, as Ubuntu 24.04 runs. Sign-in emails go to a real inbox (Mailpit) and Playwright clicks the link. The Helm chart is installed on a real cluster (kind).

## Incidents

None of these reached students: the last one happened on the first day live, before anyone else used the app. Most have a test now, so they can't come back unnoticed.

| Date | What happened | Why | Fix |
|---|---|---|---|
| Dec 18, 2026 | The smoke test failed in CI now and then, with no message | `curl ... \| grep --quiet` under `pipefail`: grep exits at its first match, curl fails writing to the closed pipe, and the pipeline fails though the check passed | Read the whole output, then give it to grep (`24be972`); shellcheck flags the pattern (SC2337) |
| Dec 18, 2026 | CI on `main` failed twice in the smoke test's sign-in step | It fetched the newest email twice. When a new one arrived in between, the token came from the old email | One fetch for both checks (`be1526e`) |
| Dec 18, 2026 | Right after the API was replaced, as a deploy does, the page got 502 for up to 10 seconds | Docker gave the new API container a new address, and nginx kept the old one for 10 seconds | Look it up again after 1 second (`f7fe63c`). `scripts/test-api-moves.sh` makes sure the address changes, and it fails with the old setting |
| Dec 18, 2026 | With 200 students in the load test, 26% of requests failed and joining took up to 2.5 minutes | After every change, all 200 pages read the course at once and used all 15 database connections | At most 4 pages read at once (`a7ec19d`), tested in `test_live.py` |
| Dec 18, 2026 | Trivy found 4 critical CVEs in the web image's nginx | Its base image, `nginxinc/nginx-unprivileged`, had stopped getting updates in October | nginx's official image, run as the same non-root user; Trivy runs in CI now |
| Dec 18, 2026 | The API wouldn't start on Kubernetes | The image named its user (`appuser`), and Kubernetes needs a number to check it isn't root | `USER 10001` (`49aa4c2`) |
| Dec 18, 2026 | A front-end test failed in CI on a change that only touched the README | It checked the page's heading had focus the moment the heading appeared, which can be just before React's effect focuses it | Wait for the focus, in all five tests that did this (`c79162e`) |
| Dec 18, 2026 | The first deploy couldn't sign in to AWS ("Not authorized to perform sts:AssumeRoleWithWebIdentity") | The repository uses GitHub's immutable OIDC subjects, which name it by its numeric IDs as well, and the AWS role trusted only the plain `owner/name` form | The role trusts the subject GitHub sends (`github_subject`), read from GitHub's API (`23dae32`) |
| Dec 18, 2026 | On the first day live, a sign-in looked like it had failed: Safari showed the sign-in page again | The link was asked for in Safari but opened in Chrome, the default browser, and a sign-in counts only in the browser where the link is opened | The screens and the email say to open the link in the same browser (`171bf37`). A code to type in would remove the problem ([known issues](docs/known-issues.md#sign-in)) |

## Docs

- [Version 1 spec](docs/spec.md): roles, rules, screens, tables and API
- [Deploying to AWS](docs/deploy.md): setup, costs, day-to-day operations, restores
- [Monitoring](docs/monitoring.md): metrics, alerts, the Grafana Cloud setup
- [Kubernetes](docs/kubernetes.md): the Helm chart, running it on kind, and why the live app doesn't use it
- [Load test](loadtest/README.md): 200 students in one queue, what broke and the fix
- [Known issues](docs/known-issues.md): what's missing or weak, and what would fix it
- [Weekly notes](docs/weekly-notes.md): uptime, response time and queue numbers, copied every Sunday
