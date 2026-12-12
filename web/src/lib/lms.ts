// Learning (LMS) types and the small pure helpers the screens share.

export type StepKind = "package" | "lesson" | "quiz" | "link";
export type CourseStatus = "draft" | "published" | "archived";
export type Standard = "scorm12" | "scorm2004" | "xapi" | "cmi5";

export const STANDARD_LABEL: Record<Standard, string> = {
  scorm12: "SCORM 1.2",
  scorm2004: "SCORM 2004",
  xapi: "xAPI",
  cmi5: "cmi5",
};

export type Block =
  | { type: "heading" | "text" | "callout"; text: string }
  | { type: "list"; items: string[] }
  | { type: "video"; url: string; caption?: string };

export interface QuizOption {
  id: string;
  text: string;
}
export interface QuizQuestion {
  id: string;
  prompt: string;
  options: QuizOption[];
  correct: string[];
  explanation?: string;
}
export interface QuizConfig {
  questions: QuizQuestion[];
  pass_mark?: number;
  max_tries?: number;
}

export interface PackageInfo {
  id: string;
  standard: Standard;
  title: string;
  files: number;
  size_bytes: number;
}

export interface Step {
  id: string;
  ordinal: number;
  kind: StepKind;
  title: string;
  minutes: number;
  required: boolean;
  task_ids: string[];
  object_keys: string[];
  package: PackageInfo | null;
  config?: Record<string, unknown>;
}

export interface CourseRow {
  id: string;
  code: string;
  title: string;
  summary: string;
  category: string;
  status: CourseStatus;
  steps: number;
  minutes: number;
  kinds: StepKind[];
  enrolled: number;
  completed: number;
  certificate: boolean;
  self_enrol: boolean;
  programme_code: string | null;
}

export interface AssignmentRule {
  id: string;
  audience: "all" | "role";
  value: string | null;
  due_days: number | null;
}

export interface Course {
  id: string;
  code: string;
  title: string;
  summary: string;
  category: string;
  status: CourseStatus;
  pass_mark: number;
  certificate: boolean;
  sequential: boolean;
  self_enrol: boolean;
  programme_code: string | null;
  items: Step[];
  assignments?: AssignmentRule[];
}

export interface Person {
  id: string;
  name: string;
  work_role: string | null;
}

// ---- reports

export interface OverviewCourse {
  id: string;
  title: string;
  status: CourseStatus;
  steps: number;
  enrolled: number;
  completed: number;
  completion_rate: number;
  avg_score: number | null;
  overdue: number;
  linked_guides: number;
  guide_use: number | null;
}
export interface Overview {
  courses: number;
  drafts: number;
  learners: number;
  enrolments: number;
  completed: number;
  in_progress: number;
  not_started: number;
  overdue: number;
  completion_rate: number;
  avg_score: number | null;
  certificates: number;
  by_course: OverviewCourse[];
  trend: { week: string; completed: number }[];
  attention: { enrolment_id: string; learner: string; work_role: string | null; course: string; due_at: string; progress: number }[];
}
export interface LearnerRow {
  enrolment_id: string;
  user_id: string;
  name: string;
  work_role: string | null;
  status: "not_started" | "in_progress" | "completed" | "overdue";
  progress: number;
  score: number | null;
  due_at: string | null;
  completed_at: string | null;
  last_activity_at: string | null;
  source: string;
}
export interface CourseReport {
  course: { id: string; title: string };
  summary: { enrolled: number; completed: number; overdue: number };
  items: { id: string; title: string; kind: StepKind; started: number; completed: number; avg_score: number | null; avg_minutes: number }[];
  questions: { item: string; id: string; prompt: string; answered: number; correct_rate: number }[];
  learners: LearnerRow[];
  on_the_job: { tasks: string[]; lookups_30d: number; completers: number; completers_using: number };
}

// ---- learner side

export interface Guide {
  task_id: string;
  label: string;
  available: boolean;
}
export interface MyCourseRow {
  id: string;
  title: string;
  summary: string;
  category: string;
  steps: number;
  minutes: number;
  enrolled: boolean;
  status: "not_started" | "in_progress" | "completed" | null;
  progress: number;
  score: number | null;
  due_at: string | null;
  overdue: boolean;
  completed_at: string | null;
  next_item_id: string | null;
  certificate_id: string | null;
}
export interface MyCourses {
  assigned: MyCourseRow[];
  completed: MyCourseRow[];
  catalogue: MyCourseRow[];
}
export interface MyStep extends Step {
  state: "not_started" | "in_progress" | "done";
  score: number | null;
  locked: boolean;
  guides: Guide[];
}
export interface MyCourse extends MyCourseRow {
  items: MyStep[];
  pass_mark: number;
  sequential: boolean;
}
export interface QuizResult {
  id: string;
  correct: boolean;
  chosen: string[];
  correct_ids: string[];
  explanation: string;
}
export interface MyItem extends Omit<MyStep, "locked"> {
  course: { id: string; title: string };
  body: {
    blocks?: Block[];
    url?: string;
    note?: string;
    questions?: { id: string; prompt: string; multiple: boolean; options: QuizOption[] }[];
    pass_mark?: number;
    max_tries?: number | null;
    tries?: number;
    last?: { score: number; results: QuizResult[]; passed: boolean } | null;
  };
}
export interface QuizOutcome {
  score: number;
  passed: boolean;
  pass_mark: number;
  right: number;
  total: number;
  results: QuizResult[];
  tries: number;
  max_tries: number | null;
  course: MyCourse;
}
export interface Certificate {
  id: string;
  number: string;
  verify_code: string;
  holder_name: string;
  course_title: string;
  org_name: string;
  score: number | null;
  issued_at: string;
}

// ---- helpers

export const KIND_LABEL: Record<StepKind, string> = {
  lesson: "Lesson",
  quiz: "Quiz",
  link: "Link or video",
  package: "Package",
};

export function stepLabel(step: Pick<Step, "kind" | "package">): string {
  if (step.kind === "package") return step.package ? STANDARD_LABEL[step.package.standard] : "Package";
  return KIND_LABEL[step.kind];
}

/** "Due in 3 days", "Due today", "2 days overdue". */
export function dueLabel(due: string | null | undefined, now: Date = new Date()): string | null {
  if (!due) return null;
  const days = Math.round((new Date(due).getTime() - now.getTime()) / 86_400_000);
  if (days > 1) return `Due in ${days} days`;
  if (days === 1) return "Due tomorrow";
  if (days === 0) return "Due today";
  if (days === -1) return "1 day overdue";
  return `${-days} days overdue`;
}

export function minutesLabel(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

export function sizeLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function percent(part: number, whole: number): number {
  return whole ? Math.round((100 * part) / whole) : 0;
}

/** What is wrong with a quiz the author is editing, or null when it can be saved. */
export function quizProblem(questions: QuizQuestion[]): string | null {
  if (questions.length === 0) return "Add at least one question.";
  for (const [i, q] of questions.entries()) {
    const n = i + 1;
    if (!q.prompt.trim()) return `Question ${n} needs a prompt.`;
    const options = q.options.filter((o) => o.text.trim());
    if (options.length < 2) return `Question ${n} needs at least two answers.`;
    if (!q.correct.some((c) => options.some((o) => o.id === c))) return `Mark the right answer for question ${n}.`;
  }
  return null;
}

/** What is wrong with a lesson the author is editing, or null when it can be saved. */
export function lessonProblem(blocks: Block[]): string | null {
  const filled = blocks.filter((b) => (b.type === "list" ? b.items.some((x) => x.trim()) : b.type === "video" ? b.url.trim() : b.text.trim()));
  return filled.length === 0 ? "Add some content to the lesson." : null;
}

/** An embeddable address for a video link, or null if it should open as a normal link. */
export function embedUrl(url: string): { kind: "iframe" | "video"; src: string } | null {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./, "");
    if (host === "youtu.be") return { kind: "iframe", src: `https://www.youtube-nocookie.com/embed/${u.pathname.slice(1)}` };
    if (host === "youtube.com" && u.searchParams.get("v")) return { kind: "iframe", src: `https://www.youtube-nocookie.com/embed/${u.searchParams.get("v")}` };
    if (host === "vimeo.com" && /^\/\d+/.test(u.pathname)) return { kind: "iframe", src: `https://player.vimeo.com/video/${u.pathname.split("/")[1]}` };
    if (/\.(mp4|webm|ogg)$/i.test(u.pathname)) return { kind: "video", src: url };
  } catch {
    /* not a web address */
  }
  return null;
}

export function newId(prefix: string): string {
  return `${prefix}${Math.random().toString(36).slice(2, 8)}`;
}

/** A copy of the list with two entries swapped (used to move a step or block up or down). */
export function swapped<T>(list: readonly T[], i: number, j: number): T[] {
  const next = [...list];
  const a = next[i];
  const b = next[j];
  if (a === undefined || b === undefined) return next;
  next[i] = b;
  next[j] = a;
  return next;
}
