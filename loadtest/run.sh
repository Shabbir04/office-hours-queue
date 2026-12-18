#!/usr/bin/env bash
# Runs the load test against the Docker Compose stack on this computer:
#
#   docker compose up --build --detach --wait
#   loadtest/run.sh                      # 200 students for 3 minutes
#   STUDENTS=200 MINUTES=5 LABEL=after-fix loadtest/run.sh
#
# Results go to loadtest/results/LABEL_*.csv, and a summary is printed at the end.
set -euo pipefail
cd "$(dirname "$0")/.."

STUDENTS="${STUDENTS:-200}"
MINUTES="${MINUTES:-3}"
LABEL="${LABEL:-run}"
HOST="${HOST:-http://localhost:8080}"

if [ ! -x loadtest/.venv/bin/locust ]; then
  python3 -m venv loadtest/.venv
  loadtest/.venv/bin/pip install --quiet -r loadtest/requirements.txt
fi

echo "== Making a course with $STUDENTS students and open office hours"
docker compose exec -T -e STUDENTS="$STUDENTS" api python - < loadtest/seed.py > loadtest/people.json

mkdir -p loadtest/results
echo "== $STUDENTS students and a TA for $MINUTES minutes"
# Every student page is open at once within 10 seconds, as when a TA shares the link.
PEOPLE=loadtest/people.json loadtest/.venv/bin/locust --locustfile loadtest/locustfile.py \
  --headless --host "$HOST" --users "$((STUDENTS + 1))" --spawn-rate 20 \
  --run-time "${MINUTES}m" --csv "loadtest/results/$LABEL" --only-summary 2>&1 \
  | grep -v "^\[" || true

echo "== The API and database at the end"
docker stats --no-stream --format '{{.Name}}: CPU {{.CPUPerc}}, memory {{.MemUsage}}' \
  "$(docker compose ps --quiet api)" "$(docker compose ps --quiet db)"
