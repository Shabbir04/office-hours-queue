# Office Hours Queue

A live queue for university office hours. Students join from their phone with a topic and see their spot in line. TAs see who is next and call them in order, whether the student is in the room or on Zoom.

**Status:** in development. Version 1 is due to launch in a Loyola University Chicago course in February 2027.

## Stack

- **Front end:** React and TypeScript (Vite)
- **Back end:** FastAPI (Python), with WebSockets for live updates
- **Database:** PostgreSQL, with Alembic migrations
- **Tests:** pytest, Vitest, Playwright
- **Delivery:** Docker Compose, GitHub Actions, AWS (EC2, S3, ECR, SSM) managed with Terraform, nginx with Let's Encrypt
- **Monitoring:** Prometheus metrics, Grafana Alloy, node_exporter and postgres_exporter, into Grafana Cloud
- **Kubernetes practice:** a Helm chart, tested on a kind cluster in CI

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

The database takes its password from `.env` the first time it starts. Changing `.env` later doesn't change the database's password unless you also delete the data with `docker compose down --volumes`.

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

Playwright drives two real browser windows, a TA and a student, against the whole app in Docker: sign in with links read from Mailpit, create a course, open office hours, join with the keyboard only, call, mark helped. Both windows must update without reloading, and axe must find no WCAG 2.1 AA problems. A second test cuts the student's live connection, calls them meanwhile, and checks the page reconnects and catches up.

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
- **Deploy:** on pushes to `main`, after every other job passes, [`deploy.yml`](.github/workflows/deploy.yml) builds the images and installs them on the AWS server. It's skipped until the AWS setup in [docs/deploy.md](docs/deploy.md) is done.

## Deploying

The live server is one EC2 instance made by Terraform ([`infra/`](infra)). Every merge to `main` deploys to it through GitHub Actions, with no AWS keys stored in GitHub. Nightly backups go to S3. [docs/deploy.md](docs/deploy.md) has the one-time setup, costs, rollbacks, restores and how it's tested.

### Why one server, not Kubernetes

The app also runs on Kubernetes from a Helm chart (`scripts/kind-up.sh` starts it on a local kind cluster), but the live app stays on one server. One course doesn't need more. An EKS control plane alone would cost about $73 a month, against a $0 budget, and running Kubernetes on the same 2 GB server would take memory from the app. The risks one server has are covered by nightly backups, Terraform that rebuilds it, and an outside uptime check. With several courses, or a need for deploys with no break at all, the chart is the starting point: live updates already work with any number of API processes. [docs/kubernetes.md](docs/kubernetes.md) has the details.

## Load test

[Locust](https://locust.io) plays 200 students with the course page open in one queue, and a TA calling the next student every 3 seconds ([loadtest/](loadtest/README.md)). The first run broke: after each change, all 200 pages re-read the course at once and took every database connection. A quarter of requests failed, and joining the line took up to 2.5 minutes. Now at most 4 pages read at once. The second run had no failures; joining took 34 ms at the 95th percentile, and every page showed the line moving within 0.33 s.

## Docs

- [Version 1 spec](docs/spec.md): roles, rules, screens, tables and API
- [Deploying to AWS](docs/deploy.md): setup, costs, day-to-day operations, restores
- [Monitoring](docs/monitoring.md): metrics, alerts, the Grafana Cloud setup
- [Kubernetes](docs/kubernetes.md): the Helm chart, running it on kind, and why the live app doesn't use it
- [Load test](loadtest/README.md): 200 students in one queue, what broke and the fix
- [Known issues](docs/known-issues.md): what's missing or weak, and what would fix it
