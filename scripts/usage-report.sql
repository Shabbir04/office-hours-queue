-- Usage numbers for the build plan's metrics table and the resume bullet.
-- Read only. On the server (docs/deploy.md, "Day to day"):
--   sudo docker exec -i office-hours-queue-db-1 sh -c 'psql -U "$POSTGRES_USER" -d office_hours' \
--     < /opt/ohq/current/scripts/usage-report.sql
-- Uptime and response time come from UptimeRobot and Grafana, not from the database.
-- Delete test courses before a pilot starts, or they count too.

-- 1. Totals across all courses. A wait is the time from joining the line to being called.
WITH visits AS (
  SELECT e.student_id, e.status, e.joined_at, e.called_at, e.called_by
  FROM queue_entries e
),
span AS (
  SELECT min(joined_at) AS first_visit, max(joined_at) AS last_visit FROM visits
),
waits AS (
  SELECT v.joined_at, extract(epoch FROM v.called_at - v.joined_at) / 60 AS minutes
  FROM visits v
  WHERE v.called_at IS NOT NULL
)
SELECT 1 AS n, 'Students served (helped at least once)' AS metric,
       count(DISTINCT student_id) FILTER (WHERE status = 'helped')::text AS value
FROM visits
UNION ALL
SELECT 2, 'Visits helped', count(*) FILTER (WHERE status = 'helped')::text FROM visits
UNION ALL
SELECT 3, 'No-shows', count(*) FILTER (WHERE status = 'no_show')::text FROM visits
UNION ALL
SELECT 4, 'Sessions run', count(*)::text FROM office_hours_sessions
UNION ALL
SELECT 5, 'TAs who called a student', count(DISTINCT called_by)::text FROM visits
UNION ALL
SELECT 6, 'Courses with a session', count(DISTINCT course_id)::text FROM office_hours_sessions
UNION ALL
SELECT 7, 'Average wait, all time (minutes)', round(avg(minutes), 1)::text FROM waits
UNION ALL
SELECT 8, 'Average wait, first 2 weeks (minutes)', round(avg(minutes), 1)::text
FROM waits, span WHERE joined_at < first_visit + interval '14 days'
UNION ALL
SELECT 9, 'Average wait, last 2 weeks (minutes)', round(avg(minutes), 1)::text
FROM waits, span WHERE joined_at > last_visit - interval '14 days'
UNION ALL
SELECT 10, 'First visit (Chicago date)',
       to_char(first_visit AT TIME ZONE 'America/Chicago', 'YYYY-MM-DD') FROM span
UNION ALL
SELECT 11, 'Last visit (Chicago date)',
       to_char(last_visit AT TIME ZONE 'America/Chicago', 'YYYY-MM-DD') FROM span
ORDER BY n;

-- 2. Each course: is it used every week? A week runs Monday to Sunday, in Chicago time.
SELECT c.code, c.term,
       count(DISTINCT s.id) AS sessions,
       count(DISTINCT date_trunc('week', s.opened_at AT TIME ZONE 'America/Chicago'))
         AS weeks_with_a_session,
       count(DISTINCT e.student_id) FILTER (WHERE e.status = 'helped') AS students_helped,
       round(avg(extract(epoch FROM e.called_at - e.joined_at)) / 60, 1) AS average_wait_minutes
FROM courses c
LEFT JOIN office_hours_sessions s ON s.course_id = c.id
LEFT JOIN queue_entries e ON e.session_id = s.id
GROUP BY c.id, c.code, c.term
ORDER BY c.id;
