// Learning (LMS) types and the small pure helpers the screens share.

export type StepKind = "package" | "lesson" | "quiz" | "link" | "video";
export type EditableKind = "lesson" | "quiz" | "link";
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
  audience: "all" | "role" | "group";
  value: string | null;
  label?: string | null;
  path_id?: string | null;
  due_days: number | null;
}

export interface Group {
  id: string;
  name: string;
  description: string;
  members: number;
}
export interface GroupDetail extends Group {
  people: { id: string; name: string; work_role: string | null; email: string | null }[];
}

export interface PathRule {
  audience: "all" | "role" | "group";
  value: string | null;
  label: string | null;
  due_days: number | null;
}
export interface PathRow {
  id: string;
  code: string;
  title: string;
  summary: string;
  sequential: boolean;
  courses: { id: string; title: string; status: CourseStatus; minutes: number }[];
  rules: PathRule[];
}
export interface MyPath {
  id: string;
  title: string;
  summary: string;
  sequential: boolean;
  done: number;
  total: number;
  courses: MyCourseRow[];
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
  prerequisite_ids?: string[];
  valid_months?: number | null;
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
export interface QuestionStat {
  item: string;
  id: string;
  prompt: string;
  answered: number;
  correct_rate: number;
  first_try_rate: number | null;
  options: { id: string; text: string; correct: boolean; chosen_pct: number }[];
  top_wrong: string | null;
  top_wrong_pct: number | null;
  flag: "check_key" | "hard" | "easy" | null;
}
export interface CourseReport {
  course: { id: string; title: string };
  summary: { enrolled: number; completed: number; overdue: number };
  items: { id: string; title: string; kind: StepKind; started: number; completed: number; avg_score: number | null; avg_minutes: number }[];
  questions: QuestionStat[];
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
  certificate_expires_at?: string | null;
  certificate_state?: CertState | null;
  blocked_by?: { id: string; title: string }[];
}
export type CertState = "valid" | "expiring" | "expired" | "no_expiry";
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
  expires_at?: string | null;
  state?: CertState;
}

// ---- helpers

export const KIND_LABEL: Record<StepKind, string> = {
  lesson: "Lesson",
  quiz: "Quiz",
  link: "Link",
  video: "Video",
  package: "Package",
};

// ---- who is stuck, certificates, messages

export type StuckReason = "quiz_failed" | "overdue" | "stalled" | "not_started";
export interface StuckRow {
  enrolment_id: string;
  user_id: string;
  learner: string;
  work_role: string | null;
  course_id: string;
  course: string;
  reason: StuckReason;
  detail: string;
  idle_days: number;
  due_at: string | null;
  progress: number;
  email: boolean;
}
export interface StuckReport {
  people: StuckRow[];
  counts: Partial<Record<StuckReason, number>>;
}
export const STUCK_LABEL: Record<StuckReason, string> = {
  quiz_failed: "Failing the quiz",
  overdue: "Overdue",
  stalled: "Gone quiet",
  not_started: "Not started",
};
export interface CertDue {
  certificate_id: string;
  enrolment_id: string;
  learner: string;
  course: string;
  expires_at: string;
  state: CertState;
  days: number;
}

export interface Reminders {
  enabled: boolean;
  due_soon_days: number;
  overdue_every_days: number;
  expiry_days: number;
  digest: boolean;
  digest_weekday: number;
}
export interface Brand {
  name: string;
  short_name: string;
  colour: string;
  logo: string | null;
}
export interface OrgSettings {
  reminders: Reminders;
  brand: Brand;
  mail: { backend: string; sends_real_email: boolean };
}
export interface MailRow {
  id: string;
  kind: string;
  to: string;
  subject: string;
  body: string;
  status: "queued" | "recorded" | "sent" | "failed";
  error: string | null;
  created_at: string;
  sent_at: string | null;
}
export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export interface ImportRow {
  row: number;
  action: "create" | "update" | "error";
  name: string;
  email: string;
  username: string;
  role: string;
  work_role: string;
  groups: string[];
  problems: string[];
}
export interface ImportPreview {
  dry_run: boolean;
  summary: { create: number; update: number; error: number };
  rows: ImportRow[];
}
export interface ImportResult {
  dry_run: false;
  summary: ImportPreview["summary"];
  created: { name: string; username: string; password: string }[];
  updated: number;
}

export interface SsoSettings {
  enabled: boolean;
  issuer: string;
  client_id: string;
  has_secret: boolean;
  email_domains: string[];
  default_role: string;
  default_work_role: string | null;
  auto_provision: boolean;
  redirect_uri: string;
}

/** How a certificate stands today, in words a learner understands. */
export function certLabel(state: CertState | null | undefined, expires: string | null | undefined): string | null {
  if (!state || state === "no_expiry" || !expires) return null;
  const when = new Date(expires).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  if (state === "expired") return `Expired ${when}`;
  if (state === "expiring") return `Renew by ${when}`;
  return `Valid until ${when}`;
}

/** A CSV with the given rows, quoted so commas and quotes in names survive. */
export function toCsv(rows: string[][]): string {
  return rows.map((r) => r.map((v) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)).join(",")).join("\r\n");
}

/** Hex colour to a readable foreground: white or near-black, whichever has more contrast. */
export function contrastRatio(hex: string, other: string = "#ffffff"): number {
  const lum = (h: string) => {
    const v = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
    return 0.2126 * (v[0] ?? 0) + 0.7152 * (v[1] ?? 0) + 0.0722 * (v[2] ?? 0);
  };
  const a = lum(hex);
  const b = lum(other);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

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

function rgb(hex: string): [number, number, number] {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
}
function toHex(v: [number, number, number]): string {
  return `#${v.map((x) => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, "0")).join("")}`;
}
/** Mix a colour towards black (amount < 0) or white (amount > 0). */
export function mix(hex: string, amount: number): string {
  const target = amount < 0 ? 0 : 255;
  const a = Math.abs(amount);
  return toHex(rgb(hex).map((c) => c + (target - c) * a) as [number, number, number]);
}

/** CSS variables that re-colour the learner screens with a client's colour. Empty when there is none. */
export function brandVars(colour: string | null | undefined): Record<string, string> {
  if (!colour || !/^#[0-9a-f]{6}$/i.test(colour) || contrastRatio(colour) < 4.5) return {};
  return { "--blue": colour, "--blue-ink": mix(colour, -0.25), "--blue-soft": mix(colour, 0.9) };
}
