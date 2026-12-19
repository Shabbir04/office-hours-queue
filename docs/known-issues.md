# Known issues

What's known to be missing or weak, why it's accepted for now, and what would fix it. Last checked December 19, 2026.

## Security

**The API image has high-severity CVEs that Debian hasn't fixed yet.** Trivy finds them in Debian 13 packages that come with the `python:3.15-slim` base image:

| Packages | CVEs |
|---|---|
| util-linux and its libraries (`libblkid1`, `libmount1`, `libuuid1`, `login`, `mount`, ...) | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 |
| ncurses | CVE-2025-69720 |
| SQLite (`libsqlite3-0`) | CVE-2026-119373, CVE-2026-119374, CVE-2026-119379, CVE-2026-119586 |
| systemd's `libsystemd0` and `libudev1` | CVE-2026-16742 |
| `dpkg`, `libacl1` | CVE-2026-91094, CVE-2026-54369 |
| `perl-base` (Debian deferred the fix) | CVE-2026-9538 |

The app runs none of these programs, and it doesn't use SQLite. CI fails on any high or critical finding that has a fix (`scripts/scan-images.sh`), and the Dockerfile's `apt-get upgrade` takes a fix as soon as Debian ships it. **What would fix it:** a smaller base image without these packages, such as a distroless Python image.

**Fixes reach the live server only with a deploy.** Images are rebuilt when something is pushed to `main`, so a security fix released in a quiet week waits for the next change. **What would fix it:** a weekly scheduled CI run that rebuilds, scans and deploys.

**On a Mac with Apple silicon, the image scan fails on busybox.** Alpine 3.24 has the fixed busybox (1.37.0-r35) for x86_64 but not yet for arm64, so `scripts/scan-images.sh` reports it locally. CI and the server use x86_64, where the scan passes.

**Python packages aren't locked.** `pyproject.toml` lists the lowest versions that work, so every build installs the newest releases. That picks up fixes, but a build can change without a code change. pip-audit (in CI) and Trivy (on the image) check what was actually installed. The front end is locked by `package-lock.json`. **What would fix it:** a lock file (for example, with `uv lock`) and Dependabot to update it.

**Sign-in emails go through Gmail, which has a daily sending limit** (500 recipients for a personal account). Each address gets at most 5 links in 15 minutes (in the API), and each client address at most 30 at once, then one every 6 seconds (in the server's nginx, `deploy/nginx-https.conf`). That stops one computer, but requests from many networks could still use up the day's emails and block sign-in. **What would fix it:** a sending service made for this, such as Amazon SES.

**A class on one campus network shares the per-client limit.** If the network shows every student as one address, the first 30 sign-ins go through at once and the rest at one every 6 seconds. The page shows "Too many sign-in links from your network. Wait a minute and try again." Students stay signed in after the first time, so this matters only on the first day.

**Anyone with a luc.edu address can create a course**, and becomes its instructor. That's fine for one pilot course, but it's an open question in the [spec](spec.md#open-questions).

## Sign-in

**A sign-in counts only in the browser where the link is opened.** Email apps open links in the default browser, so someone who asks for a link in Safari and opens it in Chrome, or asks on a laptop and opens the email on a phone, is signed in only there. The screens and the email say to open the link in the same browser, or to copy it there. **What would fix it:** a short code in the email that can be typed on the page that asked for it.

## Feedback

**Sending feedback needs a GitHub account.** The "Send feedback" link opens a form on this repository's public issue tracker, and GitHub asks anyone who isn't signed in to sign in or make an account first. Most students won't have one, so they're likely to stop there. **What would fix it:** build the front end with `VITE_FEEDBACK_URL` set to a form that needs no GitHub account (the app then links there instead), or add a feedback form to the app itself.

## Kubernetes (practice only)

The Helm chart is tested in CI but isn't how the app runs live ([why](kubernetes.md#why-the-live-app-stays-on-one-server)). It has no HTTPS, and no per-client sign-in limit, since nginx there sees every request coming from Traefik.

## Scale

**The load test ran on a Mac, not the t3.small.** 200 students in one queue had no failures in Docker Desktop on Apple silicon ([results](../loadtest/README.md)). The server has 2 vCPUs and 2 GB, so its own limit isn't measured. **What would fix it:** run `loadtest/run.sh` against a copy of the server before a larger course uses it.

**Every open page reads the course again after each change**, about six queries each. At 200 pages that's fine (the slowest 1% saw the line move within 1.1 seconds), and at most 4 pages read at once. **What would fix it:** read the queue once per change and work out each student's spot from it.

## Not done yet (needs the owner's accounts)

These need the owner's own accounts or decisions, so they're not done in code:

- Grafana Cloud and UptimeRobot, and each alert firing once to the phone: [monitoring.md](monitoring.md)
