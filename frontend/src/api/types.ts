// The shapes the API sends. They match the Pydantic models in backend/app.

export type Role = 'student' | 'ta' | 'instructor'
export type Place = 'in_person' | 'zoom'
export type EntryStatus = 'waiting' | 'called' | 'helped' | 'no_show' | 'left'

export interface Me {
  id: number
  email: string
  name: string | null
  courses: { course_id: number; role: Role }[]
}

export interface Course {
  id: number
  code: string
  title: string
  term: string
  role: Role
  /** Only TAs and the instructor get it. */
  join_code: string | null
}

/** A course's numbers for a period, from GET /courses/{id}/stats (the instructor only). */
export interface StatsPeriod {
  sessions: number
  joined: number
  students_helped: number
  visits_helped: number
  no_shows: number
  /** null when nobody was called in the period. */
  average_wait_minutes: number | null
  /** Hours of the day (0 to 23) when students joined; hours with nobody are left out. */
  busiest_hours: { hour: number; students: number }[]
}

export interface CourseStats {
  timezone: string
  last_week: StatsPeriod
  all_time: StatsPeriod
}

export interface OfficeHoursSession {
  id: number
  course_id: number
  opened_at: string
  closed_at: string | null
}

/** One person in line, as TAs see them. */
export interface Entry {
  id: number
  student_id: number
  student_name: string | null
  student_email: string
  topic: string
  place: Place
  status: EntryStatus
  /** 1 for the next student; null once called. */
  position: number | null
  joined_at: string
  called_at: string | null
  called_by: number | null
}

export interface Queue {
  session_id: number
  open: boolean
  called: Entry[]
  waiting: Entry[]
}

/** A student's own place in line. */
export interface Spot {
  entry_id: number
  session_id: number
  status: EntryStatus
  /** null once called. */
  position: number | null
  /** How many people will be called first. */
  ahead: number
  topic: string
  place: Place
  joined_at: string
  called_at: string | null
}

/** Everything a course page shows. The live connection sends it whole after every change. */
export interface CourseState {
  course: Course
  /** The open session, or the last one if none is open. */
  session: OfficeHoursSession | null
  waiting_count: number
  /** TAs and the instructor only. */
  queue: Queue | null
  /** Students only. */
  spot: Spot | null
}

export interface Member {
  user_id: number
  email: string
  name: string | null
  role: Role
}
