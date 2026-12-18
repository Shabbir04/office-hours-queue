"""Writes the three Grafana dashboards in this folder: app health, queue and server.

    python3 monitoring/dashboards/make.py           # rewrite the JSON files
    python3 monitoring/dashboards/make.py --check   # fail if they're out of date (CI)

Edit the panels here, not the JSON. Import the JSON files into Grafana (docs/monitoring.md).
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
DS = {"type": "prometheus", "uid": "${DS_PROMETHEUS}"}
GREEN, ORANGE, RED = "green", "orange", "red"
UP_DOWN = [{"type": "value", "options": {"0": {"text": "Down"}, "1": {"text": "Up"}}}]


def steps(*pairs):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in pairs]}


def stat(title, expr, unit=None, thresholds=None, mappings=None, description=""):
    return {"type": "stat", "title": title, "description": description,
            "targets": [(expr, "")], "unit": unit, "thresholds": thresholds, "mappings": mappings}


def graph(title, targets, unit=None, thresholds=None, description=""):
    return {"type": "timeseries", "title": title, "description": description,
            "targets": targets, "unit": unit, "thresholds": thresholds}


def panel(spec, panel_id, x, y, w, h):
    defaults = {}
    if spec["unit"]:
        defaults["unit"] = spec["unit"]
    if spec["thresholds"]:
        defaults["thresholds"] = spec["thresholds"]
        if spec["type"] == "timeseries":
            defaults["custom"] = {"thresholdsStyle": {"mode": "line+area"}}
    if spec.get("mappings"):
        defaults["mappings"] = spec["mappings"]
    out = {
        "type": spec["type"], "title": spec["title"], "description": spec["description"],
        "id": panel_id, "datasource": DS, "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "targets": [
            {"refId": chr(65 + i), "datasource": DS, "expr": expr, "legendFormat": legend,
             **({"instant": True} if spec["type"] == "stat" else {})}
            for i, (expr, legend) in enumerate(spec["targets"])
        ],
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {},
    }
    if spec["type"] == "stat":
        out["options"] = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                          "colorMode": "value", "graphMode": "none", "textMode": "auto"}
    return out


def dashboard(uid, title, description, rows):
    """rows: a list of (height, [panel spec, ...]); each row's panels share its 24 columns."""
    panels, y = [], 0
    for height, specs in rows:
        width, x = 24 // len(specs), 0
        for spec in specs:
            panels.append(panel(spec, len(panels) + 1, x, y, width, height))
            x += width
        y += height
    return {
        "__inputs": [{"name": "DS_PROMETHEUS", "label": "Prometheus",
                      "description": "Your Grafana Cloud Prometheus data source",
                      "type": "datasource", "pluginId": "prometheus", "pluginName": "Prometheus"}],
        "__requires": [{"type": "datasource", "id": "prometheus", "name": "Prometheus", "version": "1.0.0"}],
        "uid": uid, "title": title, "description": description + " Made by monitoring/dashboards/make.py.",
        "tags": ["office-hours-queue"], "timezone": "browser", "refresh": "1m",
        "time": {"from": "now-6h", "to": "now"}, "schemaVersion": 39, "editable": True,
        "graphTooltip": 1, "panels": panels, "templating": {"list": []}, "annotations": {"list": []},
        "links": [{"type": "dashboards", "tags": ["office-hours-queue"], "title": "Office Hours Queue",
                   "asDropdown": True}],
    }


RATE = "$__rate_interval"
DASHBOARDS = {
    "app-health": dashboard(
        "ohq-app-health", "Office Hours Queue: app health",
        "Is the API up, answering, and answering fast?",
        [
            (5, [stat("API", 'min(up{job="ohq-api"})', thresholds=steps((RED, None), (GREEN, 1)), mappings=UP_DOWN),
                 stat("Live updates", "min(ohq_live_listener_up)", thresholds=steps((RED, None), (GREEN, 1)),
                      mappings=[{"type": "value", "options": {"0": {"text": "Down"}, "1": {"text": "Listening"}}}],
                      description="Whether the API is listening for queue changes. Down means pages won't update."),
                 stat("Requests, last hour", "sum(increase(ohq_http_requests_total[1h])) or vector(0)"),
                 stat("Errors, last hour", 'sum(increase(ohq_http_requests_total{status=~"5.."}[1h])) or vector(0)',
                      thresholds=steps((GREEN, None), (RED, 1)))]),
            (8, [graph("Requests per second, by status",
                       [(f"sum by (status) (rate(ohq_http_requests_total[{RATE}]))", "{{status}}")], unit="reqps"),
                 graph("Server errors (5xx)",
                       [(f'sum(rate(ohq_http_requests_total{{status=~"5.."}}[{RATE}])) / sum(rate(ohq_http_requests_total[{RATE}]))',
                         "share of requests")],
                       unit="percentunit", thresholds=steps((GREEN, None), (RED, 0.05)),
                       description="The HighErrorRate alert fires over 5% for 5 minutes.")]),
            (9, [graph("Response time, 95th percentile",
                       [(f"histogram_quantile(0.95, sum by (le) (rate(ohq_http_request_duration_seconds_bucket[{RATE}])))", "all requests")],
                       unit="s", thresholds=steps((GREEN, None), (RED, 0.3)),
                       description="The SlowResponses alert fires over 300 ms for 10 minutes."),
                 graph("Response time by route, 95th percentile",
                       [(f"histogram_quantile(0.95, sum by (le, route) (rate(ohq_http_request_duration_seconds_bucket[{RATE}])))", "{{route}}")],
                       unit="s")]),
        ]),
    "queue": dashboard(
        "ohq-queue", "Office Hours Queue: queue",
        "Who is waiting, for how long, and can people sign in?",
        [
            (5, [stat("Students waiting now", "sum(ohq_queue_waiting) or vector(0)"),
                 stat("Office hours open", "sum(ohq_open_sessions) or vector(0)"),
                 stat("Pages connected live", "sum(ohq_live_connections) or vector(0)"),
                 stat("Longest wait right now", "max(ohq_queue_oldest_wait_seconds) or vector(0)", unit="s",
                      thresholds=steps((GREEN, None), (ORANGE, 1200), (RED, 2700)))]),
            (8, [graph("Students waiting, by course", [("sum by (course) (ohq_queue_waiting)", "{{course}}")]),
                 graph("How long students waited before being called",
                       [("histogram_quantile(0.5, sum by (le) (rate(ohq_queue_wait_seconds_bucket[1h])))", "median"),
                        ("histogram_quantile(0.9, sum by (le) (rate(ohq_queue_wait_seconds_bucket[1h])))", "90th percentile")],
                       unit="s", description="Over the past hour, from joining the line to a TA pressing Call next.")]),
            (8, [graph("Pages connected live", [("sum(ohq_live_connections)", "connections")]),
                 graph("Sign-in emails per hour", [("sum by (result) (increase(ohq_signin_emails_total[1h]))", "{{result}}")],
                       description="The SignInEmailsFailing alert fires on any failure.")]),
        ]),
    "server": dashboard(
        "ohq-server", "Office Hours Queue: server",
        "The machine, the database and the backups.",
        [
            (5, [stat("Database", "min(pg_up)", thresholds=steps((RED, None), (GREEN, 1)), mappings=UP_DOWN),
                 stat("Disk used", '1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}',
                      unit="percentunit", thresholds=steps((GREEN, None), (ORANGE, 0.7), (RED, 0.8))),
                 stat("Time since the last backup", "time() - max(ohq_backup_last_success_timestamp_seconds)", unit="s",
                      thresholds=steps((GREEN, None), (RED, 93600)),
                      description="The BackupMissed alert fires after 26 hours."),
                 stat("Last backup size", "max(ohq_backup_size_bytes)", unit="bytes")]),
            (8, [graph("CPU used", [(f'1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}[{RATE}]))', "CPU")], unit="percentunit"),
                 graph("Memory used", [("1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes", "memory")], unit="percentunit"),
                 graph("Disk used", [('1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}', "/")],
                       unit="percentunit", thresholds=steps((GREEN, None), (RED, 0.8)),
                       description="The DiskAlmostFull alert fires over 80% for 15 minutes.")]),
            (8, [graph("Database connections", [("sum(pg_stat_database_numbackends)", "connections")]),
                 graph("Database size", [('sum(pg_database_size_bytes{datname="office_hours"})', "office_hours")], unit="bytes")]),
        ]),
}


def main():
    check = "--check" in sys.argv
    stale = []
    for name, board in DASHBOARDS.items():
        path = HERE / f"{name}.json"
        text = json.dumps(board, indent=2) + "\n"
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(path.name)
        else:
            path.write_text(text)
    if stale:
        sys.exit(f"Out of date: {', '.join(stale)}. Run python3 monitoring/dashboards/make.py")


if __name__ == "__main__":
    main()
