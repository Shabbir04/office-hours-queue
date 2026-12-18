# Office Hours Queue: version 1 spec

## The problem

In busy office hours, students don't know where they are in line, and TAs keep the order on a whiteboard or in their head. Students who join on Zoom are easy to miss.

## Who uses it

Roles belong to a course, so one person can be a TA in one course and a student in another.

| Role | Can do in version 1 |
|---|---|
| Student | Sign in with a luc.edu email, join an open session with a topic and a place (in person or Zoom), see their spot in line, leave the queue |
| TA | Open and close a session, see the queue update live, call the next student, mark them helped or no-show |
| Instructor | Create a course, add and remove TAs by email, do everything a TA can |

## Rules

- Only luc.edu emails can sign in. Sign-in is a magic link sent by email, so the app never stores passwords.
- A student can have only one active spot per session.
- Students see their own spot and how many people are ahead of them, never other students' names or topics.
- A course has at most one open session at a time.
- Anyone signed in can create a course and becomes its instructor.
- Students join through the course's join link or QR code; joining adds them to the course as a student.

## Screens

1. **Join:** pick a place, type a topic, press Join.
2. **My spot:** "You're number 3 in line", with a Leave button. Updates live.
3. **TA queue:** the waiting list in order, with Call next, Helped and No-show buttons, and Open or Close session.
4. **Course setup:** course name and term, the join link and QR code, the TA list.

All four screens work on a phone and with a keyboard and screen reader.

## Tables (PostgreSQL)

| Table | Columns |
|---|---|
| `users` | id, email (unique), name, created_at |
| `courses` | id, code (e.g. COMP 330), title, term (e.g. Spring 2027), join_code (unique), created_by, created_at |
| `course_members` | course_id, user_id, role (`student`, `ta`, `instructor`); one row per person per course |
| `office_hours_sessions` | id, course_id, opened_by, opened_at, closed_at (empty while open) |
| `queue_entries` | id, session_id, student_id, topic (up to 200 characters), place (`in_person`, `zoom`), status (`waiting`, `called`, `helped`, `no_show`, `left`), joined_at, called_at, called_by, finished_at |
| `login_tokens` | id, email, token_hash, created_at, expires_at (15 minutes), used_at |
| `auth_sessions` | id, user_id, token_hash, created_at, expires_at (14 days), revoked_at |

A partial unique index on `queue_entries (session_id, student_id)`, limited to `waiting` and `called` rows, enforces one active spot per student. Magic-link tokens and session cookies are stored only as SHA-256 hashes, and a magic link works once.

The resume numbers come straight from these tables: wait time is `called_at - joined_at`, students served counts distinct students with a `helped` entry, and sessions run counts `office_hours_sessions`.

## API (FastAPI, under `/api/v1`)

| Method and path | Who | What it does |
|---|---|---|
| `GET /health` | anyone | Returns `{"status": "ok"}` |
| `POST /auth/magic-link` | anyone | Emails a sign-in link to a luc.edu address (other addresses get 422); every luc.edu address gets the same 202, so it doesn't reveal who has an account; at most 5 links per address per 15 minutes (429) |
| `POST /auth/verify` | anyone | Trades the link's token for an HttpOnly, SameSite=Lax session cookie |
| `POST /auth/logout` | anyone | Ends this browser's session |
| `GET /me` | signed in | The user and their role in each course |
| `PATCH /me` | signed in | Sets the name TAs see |
| `POST /courses` | signed in | Creates a course; the creator becomes instructor |
| `GET /courses` | signed in | Courses the user belongs to |
| `POST /courses/join/{join_code}` | signed in | Adds the user to the course as a student |
| `GET /courses/{course_id}/tas` | instructor | The TA list, for the course setup screen |
| `POST /courses/{course_id}/tas` | instructor | Adds a TA by email |
| `DELETE /courses/{course_id}/members/{user_id}` | instructor | Removes a TA or student |
| `POST /courses/{course_id}/sessions` | TA | Opens a session |
| `GET /courses/{course_id}/sessions/current` | member | The open session, if any |
| `POST /sessions/{session_id}/close` | TA | Closes it; anyone still waiting is marked `left`, and a student already called stays `called` so the TA can still mark them `helped` or `no_show` |
| `POST /sessions/{session_id}/entries` | student | Joins the queue with a topic and place |
| `GET /sessions/{session_id}/entries` | TA | The full queue in order |
| `GET /sessions/{session_id}/entries/me` | student | Their spot and how many are ahead |
| `DELETE /sessions/{session_id}/entries/me` | student | Leaves the queue |
| `POST /sessions/{session_id}/call-next` | TA | Calls the student who has waited longest |
| `PATCH /entries/{entry_id}` | TA | Marks a called student `helped` or `no_show` |
| `WS /ws/sessions/{session_id}` | member | Pushes live changes: TAs get the full queue, students get only their own spot |

Every endpoint checks the role, and tests prove a student can't call TA endpoints.

**Sign-in link.** The email links to the web app at `/signin#token=…`. The page shows a Sign in button that sends the token to `POST /auth/verify`. Two reasons: mail scanners such as Microsoft Safe Links open every link in an email, and a plain GET link would be used up before the student clicked it; and a token after `#` never reaches server logs or Referer headers.

**Cross-site requests.** Browsers send an `Origin` header with every POST, PATCH and DELETE. The API refuses those from any origin other than `APP_URL`, on top of the SameSite=Lax cookie.

## Not in version 1

Loyola single sign-on, Canvas, chat, AI features, a mobile app, and a "you're next" alert (added after launch only if users ask).

## Open questions

1. Does the pilot course hold office hours in person, on Zoom, or both?
2. Is it fine that students can't see who else is in line? Ask the course staff.
3. Should course creation be limited to instructors, once more than one course uses the app?
