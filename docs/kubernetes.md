# Kubernetes (practice)

The app also runs on Kubernetes, packaged as a Helm chart in [`charts/office-hours-queue`](../charts/office-hours-queue). This is practice on a laptop and in CI. The live app stays on one server with Docker Compose; the end of this page says why.

## Run it on your laptop

Needs Docker, [kind](https://kind.sigs.k8s.io), Helm and kubectl (on a Mac: `brew install kind helm`; Docker Desktop includes kubectl).

```bash
scripts/kind-up.sh        # make the cluster and install everything, about 2 minutes the first time
scripts/kind-test.sh      # the Playwright tests and a database restart, as CI runs them
kind delete cluster --name ohq
```

Then open http://localhost:8088. Sign-in emails go to Mailpit: run `kubectl port-forward --namespace ohq service/ohq-mailpit 8025:8025` and open http://localhost:8025.

`kind-up.sh`:

1. makes a one-node kind cluster from [`k8s/kind.yaml`](../k8s/kind.yaml), which forwards http://localhost:8088 to the cluster
2. installs [Traefik](https://traefik.io) as the ingress controller. Not ingress-nginx, which its maintainers retired in March 2026.
3. builds the same images Docker Compose builds, tags them by their content and loads them into the cluster
4. installs the chart with Mailpit turned on, and waits until every pod is ready

Run it again after a change: rebuilt images get new tags, so their pods are replaced.

## What's in the chart

| Part | Kubernetes objects |
|---|---|
| API | A Deployment and a Service. An init container runs `alembic upgrade head` first, retrying until PostgreSQL answers. |
| Web page | A Deployment (2 pods) and a Service. nginx passes `/api` to the API's Service by its full DNS name, since nginx's resolver ignores search domains. |
| PostgreSQL | A StatefulSet whose data lives on a PersistentVolumeClaim, and a headless Service |
| Settings | A ConfigMap (`APP_URL`, mail server, time zone) and a Secret (the database password, `DATABASE_URL`, the mail password). The password is made on the first install and kept on upgrades. |
| Traffic | An Ingress to the web page, which serves the page and passes on the API and the live WebSocket |
| Tests only | Mailpit, off unless `mailpit.enabled=true` |

Every container:

- has a readiness probe (when it gets traffic) and a liveness probe (when it's restarted)
- has CPU and memory requests and limits
- runs as a non-root user with a read-only root filesystem, no Linux capabilities and the default seccomp profile

Settings are in [`values.yaml`](../charts/office-hours-queue/values.yaml).

## How it's tested

CI's Kubernetes job runs `kind-up.sh` and then `kind-test.sh` on a fresh cluster for every pull request. `kind-test.sh` checks three things:

1. The Playwright tests pass through the Ingress: sign-in with Mailpit, two windows staying in sync, a dropped live connection, and axe on every screen.
2. The PostgreSQL pod is deleted. Kubernetes makes a new one on the same volume, and every user the tests made is still there.
3. The API's live-update listener reconnects by itself (the test waits for its `ohq_live_listener_up` metric), and Playwright passes again.

## Why the live app stays on one server

- **One server is enough.** The pilot is one course, with at most a few hundred students and a few TAs. The week 14 load test measures how far one server goes.
- **The budget is $0.** At AWS's list price, an EKS cluster costs $0.10 an hour for its control plane alone, about $73 a month: more than the server itself. Running Kubernetes yourself (k3s, say) on the same 2 GB server would take memory the app and PostgreSQL need.
- **The risks one server has are already covered:**
  - a nightly backup to S3, with a tested restore
  - Terraform that rebuilds the server
  - an outside uptime check that pages
  - a deploy that interrupts the app for a few seconds
- **Kubernetes adds parts to look after:** the cluster, its upgrades, an ingress controller, volumes. One person running a pilot would spend that time on users instead.

**What would change that:** several courses at once, a need for deploys with no break at all, or a second server so the app survives one failing. The app is ready for it:

- configuration comes from environment variables
- `/api/v1/health` works as a probe
- live updates go through PostgreSQL, so any number of API pods can serve them

This chart is the starting point. It would also need a managed database and a real certificate on the Ingress.
