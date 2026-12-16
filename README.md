# Office Hours Queue

A live queue for university office hours. Students join from their phone with a topic and see their spot in line. TAs see who is next and call them in order, whether the student is in the room or on Zoom.

**Status:** planning. Version 1 is due to launch in a Loyola University Chicago course in February 2027.

## Stack

- **Front end:** React and TypeScript (Vite)
- **Back end:** FastAPI (Python), with WebSockets for live updates
- **Database:** PostgreSQL, with Alembic migrations
- **Tests:** pytest, Vitest, Playwright
- **Delivery:** Docker Compose, GitHub Actions, AWS (EC2 and S3) managed with Terraform
- **Monitoring:** Prometheus metrics in Grafana Cloud

## Run the back end locally

Needs Python 3.13 or newer.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest                                  # run the tests
ruff check . && ruff format --check .   # lint and formatting
uvicorn app.main:app --reload           # start the API on http://127.0.0.1:8000
```

The interactive API docs are at http://127.0.0.1:8000/docs.

## Docs

- [Version 1 spec](docs/spec.md): roles, rules, screens, tables and API
