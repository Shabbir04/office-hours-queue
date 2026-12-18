# Load test: 200 students in one queue

[Locust](https://locust.io) plays a busy office hours. 200 students each have the course page open, with its live connection, and join the line; each joins again a few seconds after being helped. One TA calls the next student every 3 seconds and marks them helped.

Besides the HTTP timings, it measures what students feel: how long after the TA presses Call next each open page gets its next update ("line moved").

```bash
docker compose up --build --detach --wait
loadtest/run.sh                                  # 200 students for 3 minutes
STUDENTS=200 MINUTES=5 LABEL=mine loadtest/run.sh
```

`seed.py` makes the course, its people and a signed-in session for each, straight in the database, so the test doesn't send 200 emails. The people are marked `@loadtest.luc.edu`. Results go to `loadtest/results/`.

## Results

Run on December 18, 2026, on a Mac with Apple silicon (arm64), with Docker Desktop. That's one API process and PostgreSQL 19 from `compose.yaml`, with Locust on the same computer. The live server is a t3.small (2 vCPUs, 2 GB), so its numbers will differ; the change between the two runs is the point.

| 200 students, 3 minutes | Before the fix | After the fix |
|---|---|---|
| Requests that failed | 171 of 668 (26%) | 0 of 12,403 |
| Live connections lost | 78 | 0 |
| Join the line, 95th percentile | 148 s | 34 ms |
| Call next, 95th percentile | 149 s (only 3 calls got through) | 34 ms (60 calls) |
| Load the course page, 95th percentile | 148 s | 110 ms |
| Line moved on every page after Call next, median / 95th percentile | 0.36 s / 89 s | 0.19 s / 0.33 s |

## What slowed down first, and the fix

**Before:** the API ran out of database connections. After each change, every open page reads the course again, each in a thread holding one of the pool's 15 connections for about six queries. With 200 pages and students joining every second, those reads used every connection, all the time. Joining and calling next waited 30 seconds for a connection, then failed with 500 (`QueuePool limit of size 5 overflow 10 reached`). Failed joins were retried, which made it worse.

**The fix:** at most 4 pages read their state at once (`LIVE_REFRESHES_AT_ONCE`, in `app/api/live.py`). The rest wait their turn, and joining and calling next always find a free connection. A page waiting its turn loses nothing: it reads once, with every change made meanwhile. `test_only_a_few_pages_read_their_state_at_once` checks the limit holds and every page still gets the change.

**What would be next:** each page still reads the course itself, so a change costs about 200 × 6 queries. Reading the queue once per change and working out each student's spot from it would cut that to a few queries. At one course's size it isn't needed yet: the slowest 1% of pages see the line move within 1.1 seconds.
