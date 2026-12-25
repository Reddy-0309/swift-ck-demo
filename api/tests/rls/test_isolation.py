"""Invariants 1 to 7: one tenant can never read, change or point at another's rows."""

from __future__ import annotations

import re
import uuid
from functools import lru_cache

import psycopg
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core import audit
from app.core.db import (
    app_engine,
    build_engine,
    new_session,
    session_scope,
    tenant_scope,
    worker_engine,
)
from app.core.security import seal
from app.models import RLS_EXEMPT_TABLES, Base
from tests.conftest import DB, SUPER, make_org, make_user, url

pytestmark = pytest.mark.rls
RUNTIME = ("swift_app", "swift_worker", "swift_content", "swift_portfolio", "swift_definer")
_VERSION = (
    "(id, tenant_id, guide_id, number, state, title, language, risk, audience, task_ids,"
    " situation_codes, equipment_models, asset_ids, zone_ids, workflow_states, screen_ids,"
    " editor_refs, minor, round, hazard_check_required, row_version)"
)
_VALUES = "'draft', 'x', 'en', 'LOW'" + ", '{}'" * 8 + ", '{r}', false, 0, false, 1"
#: One valid row for every tenant table. A new table must be added here to pass.
ROWS: dict[str, str] = {
    "users": "(id, tenant_id, actor_ref, login_id, display_name, roles, status, is_minor, language,"
    " row_version) VALUES (gen_random_uuid(), :t, gen_random_uuid(), gen_random_uuid()::text, 'n',"
    " '{worker}', 'invited', false, 'en', 1)",
    "user_languages": "(tenant_id, user_id, language) VALUES (:t, :u, 'kn')",
    "user_sessions": "(id, tenant_id, user_id, refresh_hash, rotated_at, created_at, last_seen_at,"
    " expires_at, authenticated_at, mfa, user_agent) VALUES (gen_random_uuid(), :t, :u, 'h', now(),"
    " now(), now(), now(), now(), false, '')",
    "one_time_codes": "(id, tenant_id, user_id, purpose, code_hash, created_at, expires_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'reset', 'h', now(), now())",
    "totp_devices": "(tenant_id, user_id, sealed_secret, last_step) VALUES (:t, :u, :sealed, 0)",
    "recovery_codes": "(id, tenant_id, user_id, code_hash) VALUES (gen_random_uuid(), :t, :u, 'h')",
    "audit_heads": "(tenant_id, seq, entry_hash) VALUES (:t, 0, 'h')",
    "audit_entries": "(tenant_id, seq, at, action, entity_type, entity_id, details, prev_hash,"
    " entry_hash) VALUES (:t, 1, now(), 'a', 'e', 'i', '{}', 'p', 'h')",
    "counters": "(tenant_id, name, value) VALUES (:t, 'c', 1)",
    "uploads": "(id, tenant_id, created_by, created_by_ref, kind, filename, size, sha256, status,"
    " multipart_id, quarantine_key, created_at) VALUES (gen_random_uuid(), :t, :u, 'r', 'image',"
    " 'f', 1, 'h', 'pending', 'm', 'k', now())",
    "mail_messages": "(id, tenant_id, template, status, created_at) VALUES (gen_random_uuid(), :t,"
    " 'invite', 'queued', now())",
    "sources": "(id, tenant_id, document_key, revision, title, language, filename, media_type,"
    " object_key, sha256, size, status, findings, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 1, 'x', 'en', 'f', 'm', 'k', gen_random_uuid()::text, 1, 'ready',"
    " '[]', 'r')",
    "source_pages": "(tenant_id, source_id, number, text, position, lines, ocr) VALUES"
    " (:t, :source, 1, 'x', 0, '[]', false)",
    "extraction_runs": "(id, tenant_id, source_id, requested_engine, status, warnings,"
    " created_by_ref, created_at) VALUES (gen_random_uuid(), :t, :source, 'rules', 'queued',"
    " '[]', 'r', now())",
    "guides": "(id, tenant_id, key, source_changed, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, false, 'r')",
    "guide_versions": f"{_VERSION} VALUES (gen_random_uuid(), :t, :guide3, 1, {_VALUES})",
    "guide_blocks": "(tenant_id, version_id, key, position, type, text, origin) VALUES"
    " (:t, :version, gen_random_uuid(), 0, 'step', 'x', 'written')",
    "translations": "(id, tenant_id, version_id, language, revision, state, title, origin,"
    " translator_refs, round, hazard_check_required, row_version) VALUES (gen_random_uuid(), :t,"
    " :version, 'hi', 1, 'draft', '', 'person', '{r}', 0, true, 1)",
    "translation_blocks": "(tenant_id, translation_id, block_key, text) VALUES (:t, :translation,"
    " gen_random_uuid(), 'x')",
    "approvals": "(id, tenant_id, version_id, round, kind, decision, language, content_hash,"
    " hazard_hash, actor_ref, at) VALUES (gen_random_uuid(), :t, :reviewed, 1, 'sme', 'approved',"
    " 'en', 'h', 'h', 'someone-else', now())",
    "guide_comments": "(id, tenant_id, version_id, language, body, actor_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, :version, 'en', 'x', 'r', now())",
    "rights_records": "(id, tenant_id, title, holder, licence, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, 'x', 'x', 'x', 'r', 1)",
    "slide_templates": "(id, tenant_id, name, object_key, sha256, created_by_ref, created_at)"
    " VALUES (gen_random_uuid(), :t, 'x', 'k', gen_random_uuid()::text, 'r', now())",
    "media_assets": "(id, tenant_id, guide_id, version_id, plays_with_id, text_hash, language,"
    " kind, title, state, rights_id, labels, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, :guide, :version, :version, 'h', 'en', 'slides', 'x', 'building',"
    " :rights, '[]', 'r', 1)",
    "guide_dependents": "(id, tenant_id, guide_id, version_id, kind, ref, name, state, created_at)"
    " VALUES (gen_random_uuid(), :t, :guide, :version, 'course', 'x', 'x', 'active', now())",
    "search_texts": "(tenant_id, text_id, version_id, language, index_version, length)"
    " VALUES (:t, :version, :version, 'en', 1, 1)",
    "search_terms": "(tenant_id, text_id, term, sound, weight) VALUES (:t, :indexed, 'x', 'x', 1)",
    "knowledge_events": "(id, tenant_id, schema_version, event_name, actor, at, channel, context)"
    " VALUES (gen_random_uuid(), :t, '1.0', 'knowledge.viewed', 'a', now(), 'app', '{}')",
    "knowledge_needs": "(id, tenant_id, at, language, channel, reason, context)"
    " VALUES (gen_random_uuid(), :t, now(), 'en', 'app', 'NO_APPROVED_MATCH', '{}')",
    "host_apps": "(id, tenant_id, name, status, work_roles, created_by_ref, created_at,"
    " row_version) VALUES (gen_random_uuid(), :t, gen_random_uuid()::text, 'active', '{}', 'a',"
    " now(), 1)",
    "host_keys": "(id, tenant_id, host_app_id, key_hash, sealed_secret, created_at)"
    " VALUES (gen_random_uuid(), :t, :host, 'h', :sealed, now())",
    "host_claims": "(tenant_id, host_app_id, jti, expires_at) VALUES (:t, :host, 'j', now())",
    "packages": "(id, tenant_id, name, languages, key_id, object_key, sha256, size, issued_at,"
    " expires_at, created_by_ref) VALUES (gen_random_uuid(), :t, 'p', '{en}', 'k', 'o', 'h', 1,"
    " now(), now() + interval '1 day', 'a')",
    "package_items": "(tenant_id, package_id, version_id, text_id, language)"
    " VALUES (:t, :package, :version, :version, 'en')",
    "host_deployments": "(tenant_id, host_app_id, package_id, host_version, reported_at)"
    " VALUES (:t, :host, :package, '1', now())",
    "courses": "(id, tenant_id, code, track, visibility, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, gen_random_uuid()::text, 'general', 'private', 'r', 1)",
    "course_versions": "(id, tenant_id, course_id, number, state, title, description, language,"
    " ordered, row_version) VALUES (gen_random_uuid(), :t, :course2, 1, 'draft', 'x', '', 'en',"
    " true, 1)",
    "course_steps": "(id, tenant_id, version_id, key, position, kind, title, required, minutes,"
    " body, frozen) VALUES (gen_random_uuid(), :t, :course_version, gen_random_uuid(), 9, 'lesson',"
    " 'x', true, 0, '{}', '[]')",
    "step_guides": "(tenant_id, step_id, guide_id) VALUES (:t, :step, :guide)",
    "course_prerequisites": "(tenant_id, course_id, requires_id) VALUES (:t, :course, :course2)",
    "course_groups": "(tenant_id, course_id, group_id) VALUES (:t, :course, :group)",
    "question_banks": "(id, tenant_id, title, language, created_by_ref, row_version) VALUES"
    " (gen_random_uuid(), :t, 'x', 'en', 'r', 1)",
    "questions": "(id, tenant_id, bank_id, position, kind, prompt, choices, tolerance, explanation,"
    " points) VALUES (gen_random_uuid(), :t, :bank, 0, 'number', 'x', '[]', 0, '', 1)",
    "courseware": "(id, tenant_id, upload_id, title, status, label, items, warnings, files, size,"
    " created_by_ref) VALUES (gen_random_uuid(), :t, :upload, 'x', 'processing',"
    " gen_random_uuid()::text, '[]', '{}', 0, 0, 'r')",
    "courseware_files": "(tenant_id, courseware_id, path, size, media_type) VALUES"
    " (:t, :courseware, 'index.html', 1, 'text/html')",
    "videos": "(id, tenant_id, upload_id, title, status, seconds, width, height, renditions,"
    " watermark, created_by_ref) VALUES (gen_random_uuid(), :t, :upload, 'x', 'processing', 0, 0,"
    " 0, '[]', false, 'r')",
    "video_captions": "(tenant_id, video_id, language, cues, added_by_ref, updated_at) VALUES"
    " (:t, :video, 'en', '[]', 'r', now())",
    "play_sessions": "(id, tenant_id, viewer_ref, video_id, started_at, last_beat_at) VALUES"
    " (gen_random_uuid(), :t, gen_random_uuid()::text, :video, now(), now())",
    "usage_days": "(tenant_id, day, meter, amount) VALUES (:t, '2026-01-01', 'x', 1)",
    "groups": "(id, tenant_id, name, row_version) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 1)",
    "group_members": "(tenant_id, group_id, user_id, teaches) VALUES (:t, :group, :u, false)",
    "learning_paths": "(id, tenant_id, code, title, row_version) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 'x', 1)",
    "path_courses": "(tenant_id, path_id, course_id, position) VALUES (:t, :path, :course, 0)",
    "path_members": "(tenant_id, path_id, user_id) VALUES (:t, :path, :u)",
    "enrolment_rules": "(id, tenant_id, name, active, course_id, work_roles, departments,"
    " locations, created_by_ref, row_version) VALUES (gen_random_uuid(), :t, 'x', true, :course,"
    " '{}', '{}', '{}', 'r', 1)",
    "enrolments": "(id, tenant_id, user_id, course_id, source) VALUES (gen_random_uuid(), :t, :u,"
    " :course2, 'staff')",
    "step_attempts": "(id, tenant_id, enrolment_id, step_key, step_id, number, completed, seconds,"
    " state, started_at, changed_at) VALUES (gen_random_uuid(), :t, :enrolment, gen_random_uuid(),"
    " :step, 1, false, 0, '{}', now(), now())",
    "step_progress": "(tenant_id, enrolment_id, step_key, seconds) VALUES"
    " (:t, :enrolment, gen_random_uuid(), 0)",
    "package_states": "(tenant_id, attempt_id, item_id, values, completed, seconds,"
    " earlier_seconds, launch_id, seq) VALUES (:t, :attempt, 'x', '{}', false, 0, 0,"
    " gen_random_uuid(), 0)",
    "attempt_flags": "(id, tenant_id, attempt_id, code, at) VALUES (gen_random_uuid(), :t,"
    " :attempt, 'too_fast', now())",
    "launch_sessions": "(id, tenant_id, courseware_id, attempt_id, viewer_ref, viewer_name,"
    " language, expected_seconds, code_hash, code_expires_at, created_at, expires_at) VALUES"
    " (gen_random_uuid(), :t, :courseware, :attempt, 'r', '', 'en', 0, 'h', now(), now(), now())",
    "submissions": "(id, tenant_id, attempt_id, user_id, user_ref, text, state, submitted_at,"
    " marks, feedback, row_version) VALUES (gen_random_uuid(), :t, :attempt, :u, 'r', '',"
    " 'submitted', now(), '{}', '', 1)",
    "reminders": "(tenant_id, enrolment_id, kind, due_on, sent_at) VALUES"
    " (:t, :enrolment, 'day', '2026-01-01', now())",
    "training_sessions": "(id, tenant_id, course_id, step_key, title, language, place, starts_at,"
    " ends_at, capacity, sealed_secret, created_by_ref) VALUES (gen_random_uuid(), :t, :course,"
    " gen_random_uuid(), 'x', 'en', '', now(), now() + interval '1 hour', 1, :sealed, 'r')",
    "session_bookings": "(id, tenant_id, session_id, user_id, state, asked_at, comment) VALUES"
    " (gen_random_uuid(), :t, :session, :u, 'booked', now(), '')",
    "certificate_rules": "(tenant_id, course_id, renew_days) VALUES (:t, :course, 30)",
    "certificates": "(id, tenant_id, number, code, user_id, course_id, enrolment_id, holder, title,"
    " language, issued_at) VALUES (gen_random_uuid(), :t, 1, 'x', :u, :course, :enrolment, 'x',"
    " 'x', 'en', now())",
    "skills": "(id, tenant_id, name, description, row_version) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, '', 1)",
    "course_skills": "(tenant_id, course_id, skill_id, level) VALUES (:t, :course, :skill, 1)",
    "role_skills": "(tenant_id, skill_id, work_role, level) VALUES (:t, :skill, 'x', 1)",
    "engagement_settings": "(tenant_id, rewards, leaderboard, feed, questions, row_version)"
    " VALUES (:t, false, false, false, false, 1)",
    "leaderboard_members": "(tenant_id, user_id, joined_at) VALUES (:t, :u, now())",
    "point_entries": "(id, tenant_id, user_id, kind, ref, points, day) VALUES (gen_random_uuid(),"
    " :t, :u, 'step', gen_random_uuid(), 10, '2026-01-01')",
    "feed_cards": "(id, tenant_id, title, text, language, state, created_by_ref, row_version)"
    " VALUES (gen_random_uuid(), :t, 'x', 'x', 'en', 'draft', 'r', 1)",
    "feed_seen": "(tenant_id, card_id, user_id, at) VALUES (:t, :card, :u, now())",
    "course_questions": "(id, tenant_id, course_id, user_id, user_ref, text, state, answer,"
    " asked_at) VALUES (gen_random_uuid(), :t, :course, :u, 'r', 'x', 'waiting', '', now())",
    "sso_connections": "(tenant_id, issuer, client_id, domains, create_accounts, enabled,"
    " row_version) VALUES (:t, 'https://i', 'c', '{}', false, false, 1)",
    "external_identities": "(id, tenant_id, user_id, kind, issuer, subject, created_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'sso', 'i', gen_random_uuid()::text, now())",
    "sign_in_attempts": "(id, tenant_id, kind, purpose, origin, state_hash, browser_hash, nonce,"
    " created_at, expires_at) VALUES (gen_random_uuid(), :t, 'sso', 'sign_in', 'o', 'h', 'h', 'n',"
    " now(), now())",
    "scim_tokens": "(id, tenant_id, token_hash, created_by_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, 'h', 'r', now())",
    "scim_users": "(tenant_id, user_id, given_name, family_name) VALUES (:t, :u, '', '')",
    "scim_groups": "(tenant_id, group_id) VALUES (:t, :group)",
    "lti_platforms": "(id, tenant_id, name, issuer, client_id, auth_url, token_url, keys_url,"
    " deployments, enabled, sealed_key, public_key, row_version) VALUES (gen_random_uuid(), :t,"
    " 'x', gen_random_uuid()::text, 'c', 'u', 'u', 'u', '{1}', true, :sealed, '{}', 1)",
    "lti_grades": "(id, tenant_id, enrolment_id, platform_id, line_item, subject, created_at)"
    " VALUES (gen_random_uuid(), :t, :enrolment, :platform, gen_random_uuid()::text, 's', now())",
    "lti_rosters": "(id, tenant_id, platform_id, course_id, context_id, title, members_url, found,"
    " added) VALUES (gen_random_uuid(), :t, :platform, :course, gen_random_uuid()::text, 't', 'u',"
    " 0, 0)",
    "brandings": "(tenant_id, logo_upload_id, sender_name, words, row_version) VALUES (:t, :upload,"
    " '', '{}', 1)",
    "webhooks": "(id, tenant_id, name, url, style, events, enabled, sealed_secret, created_by_ref,"
    " row_version) VALUES (gen_random_uuid(), :t, 'x', 'u', 'signed', '{}', true, :sealed, 'r', 1)",
    "webhook_deliveries": "(id, tenant_id, webhook_id, event, data, created_at, attempts) VALUES"
    " (gen_random_uuid(), :t, :webhook, 'ping', '{}', now(), 0)",
    "projects": "(id, tenant_id, number, title, goal, audience, devices, languages, tool, format,"
    " state, manager_ref, timezone, workdays, day_starts, day_ends, holidays, retainer_hours)"
    " VALUES (gen_random_uuid(), :t, (random() * 1e9)::int, 'x', '', '', '{}', '{}', 'x', 'x',"
    " 'active', 'r', 'UTC', '{1}', '09:00', '18:00', '{}', 0)",
    "project_briefs": "(id, tenant_id, answers, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " '{}', 'r')",
    "project_stages": "(id, tenant_id, project_id, position, title, days, gate, rounds) VALUES"
    " (gen_random_uuid(), :t, :project, (random() * 1e9)::int, 'x', 1, 'none', 0)",
    "deliverables": "(id, tenant_id, project_id, position, title, kind, stage_id, entered_at,"
    " due_at) VALUES (gen_random_uuid(), :t, :project, 0, 'x', 'course', :stage, now(), now())",
    "project_tasks": "(id, tenant_id, deliverable_id, stage_id, title, required) VALUES"
    " (gen_random_uuid(), :t, :deliverable, :stage, 'x', true)",
    "project_events": "(id, tenant_id, project_id, at, by_ref, kind, details, note) VALUES"
    " (gen_random_uuid(), :t, :project, now(), 'r', 'x', '{}', '')",
    "builds": "(id, tenant_id, deliverable_id, stage_id, number, kind, status, sha256, note,"
    " internal_note, pages, scenes, maker_refs, created_by_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, :deliverable, :stage, (random() * 1e9)::int, 'storyboard', 'ready',"
    " 'h', '', '', '[]', '[]', '{r}', 'r', now())",
    "review_pins": "(id, tenant_id, build_id, internal, by_client, category, anchor, body, state,"
    " author_ref) VALUES (gen_random_uuid(), :t, :build, false, true, 'content', '{}', 'x', 'open',"
    " 'r')",
    "review_replies": "(id, tenant_id, pin_id, internal, body, author_ref, at) VALUES"
    " (gen_random_uuid(), :t, :pin, false, 'x', 'r', now())",
    "sign_offs": "(id, tenant_id, build_id, stage_id, build_hash, maker_refs, kind, decision, note,"
    " by_ref, at) VALUES (gen_random_uuid(), :t, :build, :stage, 'h', '{r}', 'client', 'approved',"
    " '', 'other', now())",
    "release_checks": "(tenant_id, build_id, code, state, evidence, by_ref, at) VALUES"
    " (:t, :build, 'x', 'pass', 'x', 'r', now())",
    "change_requests": "(id, tenant_id, number, project_id, title, body, state, hours, days,"
    " asked_by_ref) VALUES (gen_random_uuid(), :t, (random() * 1e9)::int, :project, 'x', 'x',"
    " 'asked', 0, 0, 'r')",
    "conversions": "(id, tenant_id, source_id, title, status, requested_engine, warnings, exported,"
    " created_by_ref) VALUES (gen_random_uuid(), :t, :source, 'x', 'queued', 'rules', '[]', '[]',"
    " 'r')",
    "assets": "(id, tenant_id, title, kind, rights_id, alt_text, note, colours, created_by_ref)"
    " VALUES (gen_random_uuid(), :t, 'x', 'font', :rights, '', '', '[]', 'r')",
    "asset_uses": "(id, tenant_id, asset_id, video_id, by_ref) VALUES (gen_random_uuid(), :t,"
    " :asset, :video, 'r')",
    "glossary_terms": "(id, tenant_id, source_language, language, term, translation, note, locked,"
    " created_by_ref) VALUES (gen_random_uuid(), :t, 'en', 'hi', gen_random_uuid()::text, 'x', '',"
    " false, 'r')",
    "string_tables": "(id, tenant_id, title, kind, source_language, languages, created_by_ref)"
    " VALUES (gen_random_uuid(), :t, 'x', 'manual', 'en', '{hi}', 'r')",
    "string_entries": "(id, tenant_id, table_id, key, position, context, text, hazard) VALUES"
    " (gen_random_uuid(), :t, :strings, gen_random_uuid()::text, 0, '', 'x', false)",
    "string_translations": "(id, tenant_id, entry_id, language, text, source_text, state, note,"
    " translator_refs) VALUES (gen_random_uuid(), :t, :entry, left(gen_random_uuid()::text, 8),"
    " 'x', 'x', 'in_progress', '', '{r}')",
    "table_outputs": "(tenant_id, table_id, language, course_id, step_keys, bank_ids, applied_at)"
    " VALUES (:t, :strings, 'hi', :course, '{}', '{}', now())",
    "culture_checks": "(tenant_id, table_id, language, code, state, note, by_ref, at) VALUES"
    " (:t, :strings, 'hi', 'names', 'ok', '', 'r', now())",
    "voice_items": "(id, tenant_id, translation_id, text, state, voice, synthetic, heard, note)"
    " VALUES (gen_random_uuid(), :t, :string, 'x', 'queued', '', false, '{}', '')",
    "scenarios": "(id, tenant_id, code, created_by_ref) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 'r')",
    "scenario_versions": "(id, tenant_id, scenario_id, number, state, title, language, body, cited,"
    " editor_refs, note) VALUES (gen_random_uuid(), :t, :scenario2, 1, 'draft', 'x', 'en', '{}',"
    " '{}', '{r}', '')",
    "scenario_guides": "(tenant_id, version_id, guide_id) VALUES (:t, :scenario_version, :guide)",
    "scenario_attempts": "(id, tenant_id, version_id, user_id, mode, state, choices, hints, hinted,"
    " results, started_at) VALUES (gen_random_uuid(), :t, :scenario_version, :u, 'assisted',"
    " 'open', '{}', 0, false, '[]', now())",
    "surveys": "(id, tenant_id, course_id, open, questions) VALUES"
    " (gen_random_uuid(), :t, :course2, true, '[]')",
    "survey_answers": "(id, tenant_id, survey_id, answers) VALUES"
    " (gen_random_uuid(), :t, :survey, '{}')",
    "survey_receipts": "(tenant_id, survey_id, user_id) VALUES (:t, :survey, :u)",
    "checklists": "(id, tenant_id, title, language, items) VALUES"
    " (gen_random_uuid(), :t, 'x', 'en', '[]')",
    "observations": "(id, tenant_id, checklist_id, user_id, subject_ref, observer_ref, day,"
    " results, note, created_at) VALUES (gen_random_uuid(), :t, :checklist, :u, 'a', 'b',"
    " current_date, '{}', '', now())",
    "kpis": "(id, tenant_id, code, name, unit, better) VALUES (gen_random_uuid(), :t,"
    " gen_random_uuid()::text, 'x', '%', 'up')",
    "kpi_values": "(tenant_id, kpi_id, month, value) VALUES (:t, :kpi, '2026-01-01', 1)",
    "reports": "(id, tenant_id, quarter, scheduled, by_ref) VALUES"
    " (gen_random_uuid(), :t, '2026-Q1', false, '')",
    "report_readers": "(tenant_id, user_id) VALUES (:t, :u)",
    "grievances": "(id, tenant_id, number, code_hash, user_id, name, language, topic, text,"
    " state, received_at, acknowledge_by, resolve_by) VALUES (gen_random_uuid(), :t, 9,"
    " md5(random()::text), :u, '', 'en', 'other', 't', 'received', now(), now(), now())",
    "grievance_entries": "(id, tenant_id, grievance_id, kind, by_name, text, at) VALUES"
    " (gen_random_uuid(), :t, :grievance, 'reply', '', 't', now())",
    "grievance_officers": "(tenant_id, name, email, row_version) VALUES"
    " (:t, 'x', 'x@example.com', 1)",
    "offline_phones": "(id, tenant_id, user_id, language, synced_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'en', now())",
    "offline_copies": "(tenant_id, phone_id, version_id) VALUES (:t, :phone, :version)",
    "usage_limits": "(tenant_id, meter, included, row_version) VALUES (:t, 'seats', 5, 1)",
    "usage_alerts": "(tenant_id, month, meter, level, at) VALUES"
    " (:t, '2026-01-01', 'seats', 80, now())",
    "consent_notices": "(id, tenant_id, version, language, text, by_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, 9, 'en', 't', 'r', now())",
    "consents": "(id, tenant_id, user_id, purpose, evidence, by_ref, given_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'leaderboard', '', 'r', now())",
    "legal_holds": "(id, tenant_id, user_id, reason, by_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, :u, 'x', 'r', now())",
    "privacy_requests": "(id, tenant_id, user_id, subject_ref, kind, state, note, asked_by_ref,"
    " answer_by, reason) VALUES"
    " (gen_random_uuid(), :t, :u, 's', 'erasure', 'open', '', 'r', now(), '')",
    "retention_settings": "(tenant_id, category, years) VALUES (:t, 'events', 1)",
    "enquiries": "(id, tenant_id, number, company, contact_name, contact_phone, need, source,"
    " state, owner_ref) VALUES (gen_random_uuid(), :t, 1, 'x', 'x', '', 'x', 'call', 'open', 'r')",
    "nda_templates": "(id, tenant_id, number, title, body, author_ref) VALUES"
    " (gen_random_uuid(), :t, 1, 'x', 'x', 'r')",
    "ndas": "(id, tenant_id, number, template_number, legal_name, title, body, sha256, state,"
    " sent_by_ref, cancelled_by_ref) VALUES (gen_random_uuid(), :t, 9, 1, 'x', 'x', 'x', 'h',"
    " 'cancelled', 'r', 'r')",
    "nda_signatures": "(id, tenant_id, nda_id, side, by_ref, name, job_title, sha256, at) VALUES"
    " (gen_random_uuid(), :t, :nda, 'client', 'c', 'x', 'x', 'h', now())",
    "quotations": "(id, tenant_id, title, scope, lines, milestones, total, payment_days,"
    " valid_until, warranty_days, state, author_ref, number, sha256, sent_by_ref, decided_at)"
    " VALUES (gen_random_uuid(), :t, 'x', 'x', '[]', '[]', 1, 0, '2030-01-01', 0, 'draft', 'r',"
    " NULL, NULL, NULL, NULL)",
    "purchase_orders": "(id, tenant_id, quotation_id, reference, ordered_on, amount, state,"
    " placed_by_ref) VALUES (gen_random_uuid(), :t, :quotation, 'x', '2030-01-01', 1, 'placed',"
    " 'r')",
    "billing_settings": "(id, tenant_id, number, data, author_ref) VALUES"
    " (gen_random_uuid(), :t, 1, '{}', 'r')",
    "billing_profiles": "(id, tenant_id, legal_name, address, state) VALUES"
    " (gen_random_uuid(), :t, 'x', 'x', '29')",
    "invoices": "(id, tenant_id, code, order_id, kind, step, description, quotation,"
    " order_reference, seller, buyer, sac, rate, taxable, cgst, sgst, igst, total, issued_on,"
    " due_on, issued_by_ref) VALUES (gen_random_uuid(), :t, left(md5(random()::text), 16),"
    " :order, 'milestone', 9, 'x', 'x', 'x', '{}', '{}', '998314', 0, 1, 0, 0, 0, 1,"
    " '2030-01-01', '2030-01-01', 'r')",
    "payments": "(id, tenant_id, invoice_id, received_on, amount, tds, reference, recorded_by_ref)"
    " VALUES (gen_random_uuid(), :t, :invoice, '2030-01-01', 1, 0, 'x', 'r')",
    "care_contracts": "(id, tenant_id, order_id, delivered_on, warranty_until, recorded_by_ref)"
    " VALUES (gen_random_uuid(), :t, :order2, '2030-01-01', '2030-01-31', 'r')",
    "care_years": "(id, tenant_id, contract_id, number, starts_on, ends_on, amount, hours,"
    " ordered_by_ref, ordered_at) VALUES (gen_random_uuid(), :t, :contract, 2, '2032-02-01',"
    " '2033-01-31', 1, 0, 'r', now())",
    "tickets": "(id, tenant_id, number, contract_id, title, body, asked_kind, kind, state,"
    " raised_by_ref, raised_on, cover, year_id, checked_by_ref, checked_at, solved_at, change_id,"
    " hours) VALUES (gen_random_uuid(), :t, (random() * 1e9)::int, :contract, 'x', 'x', 'fault',"
    " 'fault', 'new', 'r', '2031-02-02', NULL, NULL, NULL, NULL, NULL, NULL, 0)",
    "ticket_entries": "(id, tenant_id, ticket_id, kind, text, by_ref, at) VALUES"
    " (gen_random_uuid(), :t, :ticket, 'message', 'x', 'r', now())",
    "test_cases": "(id, tenant_id, deliverable_id, number, title, steps, expected, revision)"
    " VALUES (gen_random_uuid(), :t, :deliverable, (random() * 1e9)::int + 1, 'x', 'x', 'x', 1)",
    "test_runs": "(id, tenant_id, build_id, device, by_ref, started_at) VALUES"
    " (gen_random_uuid(), :t, :build, 'x', gen_random_uuid()::text, now())",
    "defects": "(id, tenant_id, number, deliverable_id, build_id, seen_build_id, title, body,"
    " severity, state, reported_by_ref) VALUES (gen_random_uuid(), :t, (random() * 1e9)::int,"
    " :deliverable, :build, :build, 'x', 'x', 'minor', 'open', 'r')",
    "test_results": "(id, tenant_id, run_id, case_id, revision, title, steps, expected, outcome,"
    " note, defect_id, at) VALUES (gen_random_uuid(), :t, :run, :case, 1, 'x', 'x', 'x', 'failed',"
    " 'x', :defect, now())",
    "defect_pictures": "(id, tenant_id, defect_id, upload_id) VALUES"
    " (gen_random_uuid(), :t, :defect, :upload)",
    "defect_entries": "(id, tenant_id, defect_id, kind, text, build_id, by_ref, at) VALUES"
    " (gen_random_uuid(), :t, :defect, 'note', 'x', :build, 'r', now())",
    "project_messages": "(id, tenant_id, project_id, audience, from_client, text, told_refs,"
    " by_ref, at) VALUES (gen_random_uuid(), :t, :project, 'team', false, 'x', '{}', 'r', now())",
    "project_meetings": "(id, tenant_id, project_id, title, held_on, present, notes, by_ref) VALUES"
    " (gen_random_uuid(), :t, :project, 'x', '2026-01-01', '', 'x', 'r')",
    "task_links": "(id, tenant_id, task_id, needs_id) VALUES"
    " (gen_random_uuid(), :t, :task, :task2)",
    "task_files": "(id, tenant_id, task_id, upload_id, by_ref, at) VALUES"
    " (gen_random_uuid(), :t, :task, :upload, 'r', now())",
    "time_entries": "(id, tenant_id, project_id, task_id, by_ref, day, hours, note) VALUES"
    " (gen_random_uuid(), :t, :project, :task, 'r', '2026-01-01', 1, '')",
    "lessons": "(id, tenant_id, project_id, title, happened, advice, by_ref) VALUES"
    " (gen_random_uuid(), :t, :project, 'x', 'x', 'x', 'r')",
    "shared_lessons": "(id, tenant_id, title, happened, advice, written_by_ref, checked_by_ref, at)"
    " VALUES (gen_random_uuid(), :t, 'x', 'x', 'x', 'r', 's', now())",
    "purges": "(id, tenant_id, category, years, before, counts, planned_by_ref, created_at) VALUES"
    " (gen_random_uuid(), :t, 'events', 2, now(), '{}', 'r', now())",
    "nudges": "(id, tenant_id, enrolment_id, by_ref, at) VALUES"
    " (gen_random_uuid(), :t, :enrolment, 'r', now())",
    "conversion_items": "(id, tenant_id, conversion_id, position, kind, content, origin, state)"
    " VALUES (gen_random_uuid(), :t, :conversion, 1, 'gap', '{}', 'written', 'proposed')",
}
#: Tables that the API itself may not write, and the role that does.
WRITERS = {
    "usage_alerts": "swift_worker",
    "courseware_files": "swift_worker",
    "reminders": "swift_worker",
    "package_states": "swift_content",
}


@lru_cache
def engine_for(table: str) -> Engine:
    return build_engine(url(WRITERS.get(table, "swift_app")), pool_size=1)


#: Keys that are meant to be the same for everybody. Any other key names its tenant or is random.
GLOBAL_KEYS: set[tuple[str, ...]] = {
    ("core.organisations", "id"),  # here the id is the tenant
    ("core.courseware", "label"),  # a random name in a web address
    ("core.invoices", "code"),  # one series for all clients, as the law wants
    ("core.invoices", "credit_code"),  # the same
    ("core.signing_keys", "key_id"),  # the platform's own keys
    ("core.worker_heartbeats", "name"),  # the platform's own processes
    ("core.login_throttles", "key"),  # a digest, used before the tenant is known
    ("core.rate_limit_buckets", "key", "slot"),  # the same
}

#: Rows that other rows point at: parameter name to table and how to make one.
PARENTS: dict[str, tuple[str, str]] = {
    "source": ("sources", ROWS["sources"]),
    "grievance": ("grievances", ROWS["grievances"].replace(":t, 9", ":t, 8")),
    "nda": (
        "ndas",
        ROWS["ndas"]
        .replace(":t, 9", ":t, 8")
        .replace("'cancelled', 'r', 'r'", "'sent', 'r', NULL"),
    ),
    "quotation": (
        "quotations",
        ROWS["quotations"]
        .replace("'draft', 'r',", "'accepted', 'r',")
        .replace("NULL, NULL, NULL, NULL", "1, 'h', 'r', now()"),
    ),
    "quotation2": (
        "quotations",
        ROWS["quotations"]
        .replace("'draft', 'r',", "'accepted', 'r',")
        .replace("NULL, NULL, NULL, NULL", "2, 'h', 'r', now()"),
    ),
    "order": (
        "purchase_orders",
        ROWS["purchase_orders"].replace(":quotation, 'x'", ":quotation2, 'y'"),
    ),
    "quotation3": (
        "quotations",
        ROWS["quotations"]
        .replace("'draft', 'r',", "'accepted', 'r',")
        .replace("NULL, NULL, NULL, NULL", "3, 'h', 'r', now()"),
    ),
    "order2": (
        "purchase_orders",
        ROWS["purchase_orders"].replace(":quotation, 'x'", ":quotation3, 'z'"),
    ),
    "contract": ("care_contracts", ROWS["care_contracts"].replace(":order2", ":order")),
    "year": (
        "care_years",
        ROWS["care_years"]
        .replace("2, '2032-02-01'", "1, '2031-02-01'")
        .replace("'2033-01-31'", "'2032-01-31'"),
    ),
    "ticket": ("tickets", ROWS["tickets"]),
    "phone": ("offline_phones", ROWS["offline_phones"]),
    "guide": ("guides", ROWS["guides"]),
    "guide2": ("guides", ROWS["guides"]),
    "guide3": ("guides", ROWS["guides"]),
    "version": ("guide_versions", ROWS["guide_versions"].replace(":guide3", ":guide")),
    "reviewed": ("guide_versions", ROWS["guide_versions"].replace(":guide3", ":guide2")),
    "translation": ("translations", ROWS["translations"].replace("'hi'", "'kn'")),
    "rights": ("rights_records", ROWS["rights_records"]),
    "host": ("host_apps", ROWS["host_apps"]),
    "package": ("packages", ROWS["packages"]),
    "upload": ("uploads", ROWS["uploads"]),
    "course": ("courses", ROWS["courses"]),
    "course2": ("courses", ROWS["courses"]),
    "course_version": ("course_versions", ROWS["course_versions"].replace(":course2", ":course")),
    "step": ("course_steps", ROWS["course_steps"].replace("9,", "8,")),
    "group": ("groups", ROWS["groups"]),
    "bank": ("question_banks", ROWS["question_banks"]),
    "courseware": ("courseware", ROWS["courseware"]),
    "video": ("videos", ROWS["videos"]),
    "path": ("learning_paths", ROWS["learning_paths"]),
    "enrolment": ("enrolments", ROWS["enrolments"].replace(":course2", ":course")),
    "attempt": ("step_attempts", ROWS["step_attempts"]),
    "session": ("training_sessions", ROWS["training_sessions"]),
    "skill": ("skills", ROWS["skills"]),
    "card": ("feed_cards", ROWS["feed_cards"]),
    "platform": ("lti_platforms", ROWS["lti_platforms"]),
    "webhook": ("webhooks", ROWS["webhooks"]),
    "project": ("projects", ROWS["projects"]),
    "stage": ("project_stages", ROWS["project_stages"]),
    "deliverable": ("deliverables", ROWS["deliverables"]),
    "build": ("builds", ROWS["builds"]),
    "task": ("project_tasks", ROWS["project_tasks"]),
    "task2": ("project_tasks", ROWS["project_tasks"]),
    "case": ("test_cases", ROWS["test_cases"]),
    "run": ("test_runs", ROWS["test_runs"]),
    "defect": ("defects", ROWS["defects"]),
    "pin": ("review_pins", ROWS["review_pins"]),
    "conversion": ("conversions", ROWS["conversions"]),
    "asset": ("assets", ROWS["assets"]),
    "strings": ("string_tables", ROWS["string_tables"]),
    "entry": ("string_entries", ROWS["string_entries"]),
    "survey": ("surveys", ROWS["surveys"].replace(":course2", ":course")),
    "checklist": ("checklists", ROWS["checklists"]),
    "kpi": ("kpis", ROWS["kpis"]),
    "scenario": ("scenarios", ROWS["scenarios"]),
    "scenario2": ("scenarios", ROWS["scenarios"]),
    "scenario_version": (
        "scenario_versions",
        ROWS["scenario_versions"].replace(":scenario2", ":scenario"),
    ),
    "string": ("string_translations", ROWS["string_translations"]),
    "invoice": ("invoices", ROWS["invoices"].replace("'milestone', 9", "'milestone', 8")),
}


CHECKED = (
    "UPDATE core.purchase_orders SET state = 'verified', checked_by_ref = 'f', checked_at = now()"
    " WHERE id = :order"
)


def parents(tenant: str) -> dict[str, object]:
    ids: dict[str, object] = {"t": tenant, "u": make_user(tenant).id, "sealed": seal("x")}
    with session_scope(tenant) as db:
        for name, (table, sql) in PARENTS.items():
            ids[name] = uuid.uuid4()
            own = f"INSERT INTO core.{table} {sql}".replace("gen_random_uuid()", ":own", 1)
            db.execute(text(own), {**ids, "own": ids[name]})
            if name in ("order", "order2"):
                # Invoices and contracts need a checked order, and an order starts unchecked.
                db.execute(text(CHECKED), {"order": ids[name]})
        # Shares its id with the translation it belongs to, as every indexed text does.
        ids["indexed"] = ids["translation"]
        db.execute(
            text(
                "INSERT INTO core.search_texts (tenant_id, text_id, version_id, translation_id,"
                " language, index_version, length)"
                " VALUES (:t, :translation, :version, :translation, 'kn', 1, 1)"
            ),
            ids,
        )
        db.execute(
            text(
                "UPDATE core.guide_versions SET state = 'in_review', round = 1,"
                " content_hash = 'h', hazard_hash = 'h' WHERE id = :reviewed"
            ),
            ids,
        )
    return ids


#: Tested on their own below, because their rows have special rules.
SPECIAL = {"organisations", "staff_assignments"}


@pytest.fixture
def two() -> tuple[str, str, uuid.UUID, uuid.UUID]:
    a, b = make_org(), make_org()
    return a, b, make_user(a).id, make_user(b).id


@pytest.fixture
def families() -> tuple[dict[str, object], dict[str, object]]:
    return parents(make_org()), parents(make_org())


def test_the_catalogue_has_no_unprotected_table() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        tables = c.execute(
            "SELECT n.nspname || '.' || c.relname, c.relrowsecurity, c.relforcerowsecurity, c.oid "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'p') "
            "AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchall()
        assert len(tables) > 10
        for name, enabled, forced, oid in tables:
            if name in RLS_EXEMPT_TABLES:
                continue
            assert enabled and forced, f"{name} must ENABLE and FORCE row-level security"
            column = "id" if name == "core.organisations" else "tenant_id"
            policies = c.execute(
                "SELECT polname, pg_get_expr(polqual, polrelid), "
                "pg_get_expr(polwithcheck, polrelid), polroles::regrole[]::text, polcmd "
                "FROM pg_policy WHERE polrelid = %s",
                (oid,),
            ).fetchall()
            ordinary = [p for p in policies if p[3] != "{swift_definer}"]
            assert len(ordinary) == 1, f"{name} needs exactly one tenant policy"
            _, using, check, _, command = ordinary[0]
            assert command == b"*" or command == "*"
            for expression in (using, check):
                assert expression and column in expression and "app.current_tenant" in expression
            for p in policies:
                if p not in ordinary:
                    assert p[4] in (b"r", "r"), f"{name}: the definer role may only read"
            nullable = c.execute(
                "SELECT attnotnull FROM pg_attribute WHERE attrelid = %s AND attname = %s",
                (oid, column),
            ).fetchone()
            assert nullable == (True,), f"{name}.{column} must be NOT NULL"


def test_every_model_table_has_a_leak_test() -> None:
    tables = {t.name for t in Base.metadata.tables.values()}
    exempt = {n.split(".")[1] for n in RLS_EXEMPT_TABLES}
    assert tables - exempt == set(ROWS) | SPECIAL


def test_runtime_roles_are_weak() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        for role in RUNTIME:
            flags = c.execute(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles "
                "WHERE rolname = %s",
                (role,),
            ).fetchone()
            assert flags == (False, False, False, False), role
            owned = c.execute(
                "SELECT count(*) FROM pg_class WHERE relkind IN ('r','p') "
                "AND relowner = %s::regrole",
                (role,),
            ).fetchone()
            assert owned == (0,), f"{role} must not own tables"


def test_foreign_keys_between_tenant_tables_include_the_tenant() -> None:
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        keys = c.execute(
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE contype = 'f' AND connamespace = 'core'::regnamespace"
        ).fetchall()
    assert keys
    for table, definition in keys:
        if "organisations(id)" in definition:  # there the id is the tenant
            assert definition.startswith("FOREIGN KEY (tenant_id) "), (table, definition)
        else:
            assert definition.startswith("FOREIGN KEY (tenant_id, "), (table, definition)


def test_no_key_is_shared_between_tenants() -> None:
    """A key without the tenant lets one client block, or find out about, another one's row."""
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        keys = c.execute(
            "SELECT i.indrelid::regclass::text, array_agg(a.attname::text),"
            " bool_or(a.atttypid = 'uuid'::regtype) FROM pg_index i JOIN pg_attribute a"
            " ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)"
            " JOIN pg_class t ON t.oid = i.indrelid WHERE i.indisunique"
            " AND t.relnamespace = 'core'::regnamespace GROUP BY i.indexrelid, i.indrelid"
        ).fetchall()
    shared = {
        (t, *sorted(cols)) for t, cols, random in keys if "tenant_id" not in cols and not random
    }
    assert shared == GLOBAL_KEYS


@pytest.mark.parametrize("table", ROWS)
def test_rows_are_invisible_and_untouchable(
    table: str, families: tuple[dict[str, object], dict[str, object]]
) -> None:
    ours, theirs = families
    a, b = ours["t"], theirs["t"]
    assert isinstance(a, str) and isinstance(b, str)
    insert = text(f"INSERT INTO core.{table} {ROWS[table]}")
    writer = engine_for(table)
    with session_scope(b, writer) as db:
        db.execute(insert, theirs)
    count = text(f"SELECT count(*) FROM core.{table} WHERE tenant_id = :t")
    with session_scope(b) as db:
        before = db.scalar(count, {"t": b})
        assert before

    with session_scope(a) as db:
        assert db.scalar(count, {"t": b}) == 0
    with session_scope("") as db:
        assert db.scalar(text(f"SELECT count(*) FROM core.{table}")) == 0
    with pytest.raises(DBAPIError, match="row-level security"), session_scope(a, writer) as db:
        db.execute(insert, theirs)

    # As the owner, which holds every privilege: forced policies still hide the rows.
    with psycopg.connect(url("swift_owner")) as c:
        c.execute("SELECT set_config('app.current_tenant', %s, true)", (a,))
        assert c.execute(f"DELETE FROM core.{table} WHERE tenant_id = %s", (b,)).rowcount == 0
        changed = c.execute(f"UPDATE core.{table} SET tenant_id = %s WHERE tenant_id = %s", (a, b))
        assert changed.rowcount == 0
    with session_scope(b) as db:
        assert db.scalar(count, {"t": b}) == before


POINTERS = [
    (table, name)
    for table, sql in ROWS.items()
    for name in ("u", "indexed", *PARENTS)
    if re.search(rf":{name}\b", sql)
]


@pytest.mark.parametrize(("table", "name"), POINTERS)
def test_a_row_cannot_point_at_another_tenants_row(
    table: str, name: str, families: tuple[dict[str, object], dict[str, object]]
) -> None:
    ours, theirs = families
    writer = session_scope(str(ours["t"]), engine_for(table))
    with pytest.raises(IntegrityError, match="foreign key"), writer as db:
        db.execute(text(f"INSERT INTO core.{table} {ROWS[table]}"), {**ours, name: theirs[name]})


def test_a_row_cannot_move_to_another_tenant(two: tuple[str, str, uuid.UUID, uuid.UUID]) -> None:
    a, b, user_a, _ = two
    with pytest.raises(DBAPIError, match="row-level security"), session_scope(a) as db:
        db.execute(
            text("UPDATE core.users SET tenant_id = :b WHERE id = :u"), {"b": b, "u": user_a}
        )


def test_organisations(two: tuple[str, str, uuid.UUID, uuid.UUID]) -> None:
    a, b, *_ = two
    with session_scope(a) as db:
        assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
        done = db.execute(text("UPDATE core.organisations SET name = 'x' WHERE id = :b"), {"b": b})
        assert done.rowcount == 0  # type: ignore[attr-defined]


def test_staff_assignments_stay_in_the_swift_tenant(
    two: tuple[str, str, uuid.UUID, uuid.UUID],
) -> None:
    a, b, user_a, _ = two
    with pytest.raises(IntegrityError, match="swift_only"), session_scope(a) as db:
        db.execute(
            text("INSERT INTO core.staff_assignments VALUES (:u, :b, now(), :a)"),
            {"u": user_a, "b": b, "a": a},
        )


def test_the_tenant_is_cleared_on_pooled_connections() -> None:
    a = make_org()
    engine = app_engine()
    engine.dispose()
    setting = text("SELECT current_setting('app.current_tenant', true)")
    with session_scope(a) as db:
        assert db.scalar(setting) == a
    with engine.connect() as c:
        assert not c.scalar(setting)
    with pytest.raises(RuntimeError), session_scope(a):
        raise RuntimeError
    with engine.connect() as c:
        assert not c.scalar(setting)
        assert c.scalar(text("SELECT count(*) FROM core.users")) == 0


def test_the_tenant_returns_after_a_commit_or_rollback_inside_a_session() -> None:
    a = make_org()
    db = new_session(a)
    try:
        for end in (db.commit, db.rollback):
            assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
            end()
        assert db.scalars(text("SELECT id FROM core.organisations")).all() == [a]
    finally:
        db.close()


def test_tenant_scope_restores_the_first_tenant() -> None:
    a, b = make_org(), make_org()
    ids = text("SELECT id FROM core.organisations")
    with session_scope(a) as db:
        with tenant_scope(db, b):
            assert db.scalars(ids).all() == [b]
        assert db.scalars(ids).all() == [a]


@pytest.mark.parametrize("tenant", ["'; DROP TABLE core.users; --", "SWIFT", "a b", "x" * 80])
def test_an_impossible_tenant_sees_nothing(tenant: str) -> None:
    with session_scope(tenant) as db:
        assert db.scalar(text("SELECT count(*) FROM core.organisations")) == 0


@pytest.mark.parametrize("engine", [app_engine, worker_engine])
def test_runtime_roles_cannot_change_the_audit_trail(engine) -> None:  # type: ignore[no-untyped-def]
    a = make_org()
    with session_scope(a, engine()) as db:
        audit.record(
            db, "org.updated", entity_type="organisation", entity_id=a, actor_ref=None, fields=["x"]
        )
    for statement in (
        "UPDATE core.audit_entries SET action = 'x'",
        "DELETE FROM core.audit_entries",
        "TRUNCATE core.audit_entries",
        "ALTER TABLE core.audit_entries DISABLE ROW LEVEL SECURITY",
    ):
        with (
            pytest.raises(DBAPIError, match=r"permission denied|must be owner"),
            session_scope(a, engine()) as db,
        ):
            db.execute(text(statement))


def test_definer_functions_are_not_open_to_everyone() -> None:
    with pytest.raises(DBAPIError, match="permission denied"), session_scope("") as db:
        db.scalars(text("SELECT core.tenant_ids()")).all()
    with (
        pytest.raises(DBAPIError, match="permission denied"),
        session_scope("", worker_engine()) as db,
    ):
        db.execute(text("SELECT * FROM core.org_directory(NULL)")).all()
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        loose = c.execute(
            "SELECT proname FROM pg_proc WHERE prosecdef AND pronamespace = 'core'::regnamespace "
            "AND (proconfig IS NULL OR NOT proconfig::text LIKE '%%search_path=pg_catalog%%')"
        ).fetchall()
    assert not loose


def test_the_content_gateway_reaches_almost_nothing() -> None:
    """It runs next to code that strangers wrote, so its database role is the narrowest."""
    with psycopg.connect(f"{SUPER}/{DB}") as c:
        found = c.execute(
            "SELECT table_name, privilege_type FROM information_schema.table_privileges"
            " WHERE grantee = 'swift_content'"
        ).fetchall()
        columns = c.execute(
            "SELECT table_name, column_name FROM information_schema.column_privileges"
            " WHERE grantee = 'swift_content' AND privilege_type = 'UPDATE'"
            " AND table_name IN ('step_attempts', 'launch_sessions')"
        ).fetchall()
    held: dict[str, set[str]] = {}
    for table, privilege in found:
        held.setdefault(table, set()).add(privilege)
    assert held == {
        "courseware": {"SELECT"},
        "courseware_files": {"SELECT"},
        "step_attempts": {"SELECT"},
        "launch_sessions": {"SELECT"},
        "attempt_flags": {"SELECT", "INSERT"},
        "package_states": {"SELECT", "INSERT", "UPDATE"},
    }
    assert set(columns) == {
        *(
            ("step_attempts", x)
            for x in ("completed", "passed", "score", "seconds", "changed_at", "counted_at")
        ),
        *(("launch_sessions", x) for x in ("cookie_hash", "opened_at")),
    }
