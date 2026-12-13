// Shared types for the API responses the web app reads. Only fields the interface uses.

export const LANGUAGES = ["en", "kn", "ta", "te", "hi", "ml", "mr", "bn"] as const;
export type Language = (typeof LANGUAGES)[number];

export const LANGUAGE_NAMES: Record<Language, { english: string; native: string; script: string }> = {
  en: { english: "English", native: "English", script: "Latin" },
  kn: { english: "Kannada", native: "ಕನ್ನಡ", script: "Kannada" },
  ta: { english: "Tamil", native: "தமிழ்", script: "Tamil" },
  te: { english: "Telugu", native: "తెలుగు", script: "Telugu" },
  hi: { english: "Hindi", native: "हिन्दी", script: "Devanagari" },
  ml: { english: "Malayalam", native: "മലയാളം", script: "Malayalam" },
  mr: { english: "Marathi", native: "मराठी", script: "Devanagari" },
  bn: { english: "Bengali", native: "বাংলা", script: "Bengali" },
};

export function isLanguage(value: string): value is Language {
  return (LANGUAGES as readonly string[]).includes(value);
}

export type RiskClass = "LOW" | "MEDIUM" | "HIGH";
export type BlockType = "step" | "warning" | "prohibition" | "condition" | "exception" | "escalation" | "note";
export type VersionState = "draft" | "in_review" | "published" | "superseded" | "withdrawn" | "suspended";

export interface Principal {
  user_id: string;
  tenant_id: string;
  home_org: string;
  is_swift_staff: boolean;
  display_name: string;
  roles: string[];
  work_role: string | null;
  capabilities: string[];
  actor: string;
  brand?: { name: string; short_name: string; colour: string; logo: string | null } | null;
}

export interface OrgBrief {
  key: string;
  name: string;
  short_name: string;
  kind: "swift" | "client";
  industry: string;
  colour: string;
  languages: string[];
  delivery_model: "A" | "B";
  maturity: string;
  workforce: number;
}

export interface GuideInfo {
  object_key: string;
  object_id: string;
  version: number;
  state: string;
  title: string;
  risk_class: RiskClass | null;
  distribution_class: string;
  languages: Record<string, string>;
}

export interface ModuleInfo {
  id: string;
  code: string;
  ordinal: number;
  titles: Record<string, string>;
  minutes: number;
  format: string;
  object_keys: string[];
  task_ids: string[];
  scenario_keys: string[];
  guides: GuideInfo[];
  missing: string[];
  scenarios: number;
  status: "ready" | "partial" | "gap";
}

export interface Programme {
  id: string;
  code: string;
  title: string;
  summary: string;
  lms_note: string;
  status: string;
  modules: ModuleInfo[];
  ready_modules: number;
}

export interface OrgOverview extends OrgBrief {
  location: string;
  sponsor: string;
  delivery_note: string;
  synthetic: boolean;
  counts: { objects: number; live: number; in_progress: number; suspended: number; withdrawn: number; scenarios: number };
  coverage: { language: string; live: number }[];
  programmes: Programme[];
  latest_package: { id: string; package_version: number; generated_at: string; object_count: number; sha256: string } | null;
}

export interface PortfolioRow extends OrgBrief {
  counts: OrgOverview["counts"];
  modules: number;
  ready_modules: number;
  views_30d: number;
  latest_package: OrgOverview["latest_package"];
}

export interface Block {
  id: string;
  type: BlockType;
  order: number;
  text: string;
  uncertain?: boolean;
  uncertainty_note?: string;
  source_span?: { quote?: string; section?: string } | null;
}

export interface Variant {
  id: string;
  language: string;
  is_source: boolean;
  title: string;
  blocks: Block[];
  state: string;
  content_hash: string;
  drafted_by: string | null;
  reviewer: string | null;
  hazard_checker: string | null;
  hazard_check_required: boolean;
  approved_at: string | null;
  review_notes: string;
}

export interface Applicability {
  roles: string[];
  task_ids: string[];
  asset_ids: string[];
  equipment_models: string[];
  situation_codes: string[];
  escalation_route: string;
}

export interface VersionSummary {
  id: string;
  object_id: string;
  object_key: string;
  title: string;
  version: number;
  state: VersionState;
  risk_class: RiskClass | null;
  effective_risk: RiskClass;
  distribution_class: "general" | "restricted";
  applicability: Applicability;
  author: string | null;
  approver: string | null;
  approved_at: string | null;
  published_at: string | null;
  effective_from: string | null;
  withdrawn_at: string | null;
  state_reason: string;
  languages: [string, string][];
  uncertain_blocks: number;
  block_count: number;
  created_at: string;
  submitted_at?: string | null;
}

export interface VersionDetail extends VersionSummary {
  source: { id: string; document_key: string; revision: number; title: string; status: string } | null;
  variants: Variant[];
  siblings: { id: string; version: number; state: string }[];
  change_reason: string;
}

export interface MediaItem {
  id: string;
  version_id: string;
  language_variant_id: string | null;
  type: "slide" | "narration" | "source_figure" | "annotated_diagram";
  title: string;
  state: string;
  stale: boolean;
  stale_reason: string;
  mime_type: string;
  size_bytes: number;
  rights_id: string;
  license_note: string;
  created_by: string | null;
  approved_by: string | null;
  file_uri: string;
}

export interface Source {
  id: string;
  document_key: string;
  revision: number;
  title: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  language: string;
  rights_cleared: boolean;
  rights_note: string;
  synthetic: boolean;
  status: string;
  uploaded_by: string | null;
  uploaded_at: string;
  section_count: number;
}

export interface PackageRow {
  id: string;
  package_version: number;
  generated_at: string;
  sha256: string;
  object_count: number;
  withdrawn_count: number;
  manifest: { generated_by: string; languages: string[]; role_scope: string[]; objects: { object_key: string; version: number; languages: string[] }[]; withdrawn: unknown[] };
}

export interface HostRow {
  id: string;
  host_key: string;
  name: string;
  kind: string;
  delivery_model: "A" | "B";
  key_prefix: string;
  active: boolean;
  note: string;
  created_at: string;
  last_seen_at: string | null;
  latest_package_version: number | null;
  deployment: { status: string; package_version: number; withdrawn_in_use: string[]; reported_at: string } | null;
}

export interface AuditRow {
  id: string;
  at: string;
  actor: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  details: Record<string, unknown>;
}

export interface ContentBlock {
  id: string;
  type: BlockType;
  order: number;
  text: string;
}

export interface MediaRef {
  media_id: string;
  type: MediaItem["type"];
  title: string;
  rendition_uri: string;
}

export interface Answer {
  request_id: string;
  outcome: "answer" | "abstain" | "need_context" | "not_permitted";
  object_id: string | null;
  object_version: number | null;
  risk_class: RiskClass | null;
  title: string | null;
  content: ContentBlock[] | null;
  source_citation: { document_key: string; revision: number; title: string; section: string } | null;
  effective_from: string | null;
  media_refs: MediaRef[] | null;
  escalation_route: string | null;
  required_context: string[] | null;
  reason: string | null;
}

export interface ContextOptions {
  role: string | null;
  tasks: { code: string; label: string; situations: string[]; needs_equipment: boolean }[];
  catalogue: Record<string, { code: string; label: string }[]>;
  languages: { code: string; name: string; has_approved_content: boolean }[];
}

export interface CourseModule {
  code: string;
  titles: Record<string, string>;
  minutes: number;
  format: string;
  tasks: string[];
  open_tasks: string[];
  relevant: boolean;
  scenarios: { id: string; key: string; title: string }[];
}

export interface Course {
  role: string | null;
  programmes: { code: string; title: string; summary: string; modules: CourseModule[] }[];
}

export interface ScenarioRow {
  id: string;
  scenario_key: string;
  version: number;
  title: string;
  task_id: string;
  linked_object_key: string;
  languages: string[];
}

export interface DemoUserGroup {
  org: string;
  name: string;
  short_name: string;
  kind: string;
  colour: string;
  users: { username: string; display_name: string; roles: string[]; work_role: string | null }[];
}

export interface ContextCodeRow {
  id: string;
  kind: string;
  code: string;
  label: string;
  description: string | null;
}

export interface PersonRow {
  id: string;
  username: string;
  display_name: string;
  roles: string[];
  work_role: string | null;
  active: boolean;
  created_at: string;
}
