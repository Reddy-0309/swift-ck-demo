"""Which tests stand for which threat in docs/SECURITY.md. ``pytest -m security`` runs them."""

from __future__ import annotations

INT, U, S = "tests/integration/test_", "tests/unit/test_", "tests/security/test_"
RLS = "tests/rls/test_isolation.py::"

THREATS: dict[str, list[str]] = {
    "T1": [
        f"{RLS}rows_are_invisible_and_untouchable",
        f"{RLS}a_row_cannot_point_at_another_tenants_row",
        f"{RLS}every_model_table_has_a_leak_test",
        f"{RLS}the_catalogue_has_no_unprotected_table",
        f"{INT}people.py::one_tenant_cannot_reach_another_through_the_api",
        f"{S}routes.py::each_route_declares_who_may_call_it",
        f"{S}routes.py::role_by_route_matrix",
    ],
    "T2": [
        f"{INT}people.py::staff_need_an_assignment_and_entering_is_audited",
        f"{INT}people.py::removing_an_assignment_stops_access_at_once",
        f"{INT}auth.py::swift_admin_must_enrol_before_getting_a_session",
    ],
    "T3": [
        f"{INT}quotations.py::who_wrote_the_offer_never_checks_its_order",
        f"{INT}review.py::no_one_approves_or_publishes_their_own_work",
        f"{INT}review.py::sql_refuses_what_the_service_refuses",
        f"{INT}review.py::one_person_cannot_hold_two_review_roles",
        f"{INT}translations.py::a_translator_never_approves_their_own_words",
        f"{INT}practice.py::an_author_with_both_roles_cannot_approve_own_work",
        f"{INT}privacy.py::an_erasure_needs_a_second_person",
        f"{INT}lifecycle.py::nobody_approves_the_client_they_proposed",
        f"{INT}lifecycle.py::who_sent_it_does_not_sign_it",
        f"{INT}lifecycle.py::the_tables_refuse_what_the_service_refuses",
    ],
    "T4": [
        f"{INT}auth.py::refresh_rotates_and_reuse_ends_the_session",
        f"{INT}auth.py::sign_out_stops_the_access_token_at_once",
        f"{INT}auth.py::no_token_ever_appears_in_a_url",
        f"{INT}packages.py::a_launch_code_works_once_for_a_minute_on_one_host",
    ],
    "T5": [
        f"{INT}auth.py::an_account_locks_after_five_failures_and_the_right_password_waits_too",
        f"{INT}auth.py::unknown_accounts_lock_in_the_same_way",
        f"{INT}auth.py::parallel_guesses_cannot_pass_the_limit",
        f"{INT}auth.py::failures_look_the_same",
        f"{INT}limits_http.py::limits_hold_across_two_api_processes",
    ],
    "T6": [
        f"{INT}packages.py::one_package_cannot_open_another",
        f"{INT}packages.py::a_hostile_package_cannot_write_from_elsewhere_or_reach_the_api",
        f"{RLS}the_content_gateway_reaches_almost_nothing",
    ],
    "T7": [
        f"{U}courseware_files.py::hostile_and_broken_packages",
        f"{U}courseware_files.py::an_xml_attack_in_the_manifest",
        f"{U}parsing.py::hostile_archives_are_refused",
        f"{U}parsing.py::xml_that_declares_entities_is_refused",
        f"{U}parsing.py::the_reader_gets_no_secrets_and_a_time_limit",
        f"{U}security.py::content_is_checked_not_the_name",
    ],
    "T8": [
        f"{U}extraction.py::orders_in_a_document_are_only_text",
        f"{U}extraction.py::an_invented_excerpt_is_rejected",
        f"{INT}sources.py::orders_in_a_document_change_nothing_but_the_findings",
    ],
    "T9": [
        f"{INT}hosts.py::bad_claims_are_refused_with_a_reason_and_recorded",
        f"{INT}hosts.py::one_claim_works_once_even_at_the_same_moment",
        f"{INT}hosts.py::a_host_cannot_speak_for_another_host_or_tenant",
        f"{INT}lti.py::a_forged_or_replayed_launch_opens_nothing",
        f"{INT}sso.py::a_token_without_a_signature_or_signed_with_the_public_key",
    ],
    "T10": [
        f"{INT}hosts.py::a_package_opens_and_every_change_to_it_is_noticed",
        f"{INT}hosts.py::a_new_signing_key_keeps_old_packages_valid_and_a_revoked_one_does_not",
        f"{INT}field.py::a_withdrawn_guide_is_off_the_list_before_anything_new_is_sent",
        f"{INT}field.py::guides_for_certain_roles_never_leave_the_service",
    ],
    "T11": [
        f"{INT}packages.py::each_flag_rule",
        f"{INT}packages.py::repeated_and_late_reports_are_ignored",
        f"{INT}teaching.py::the_server_decides_and_the_answers_stay_there",
    ],
    "T12": [
        f"{U}strings.py::a_spreadsheet_never_sees_a_formula_and_nothing_is_lost",
        f"{INT}reports.py::no_text_in_the_table_starts_a_formula",
    ],
    "T13": [
        f"{INT}audit.py::tampering_is_found",
        f"{INT}audit.py::a_checkpoint_finds_a_chain_that_was_cut_and_whose_head_was_rewound",
        f"{INT}audit.py::a_rebuilt_history_differs_from_the_checkpoint",
        f"{RLS}runtime_roles_cannot_change_the_audit_trail",
        f"{INT}telemetry.py::a_changed_audit_entry_is_found_at_night",
    ],
    "T14": [
        f"{S}outbound.py::private_and_metadata_addresses",
        f"{S}outbound.py::the_connection_goes_to_the_address_that_was_checked",
        f"{S}outbound.py::redirects_are_not_followed",
        f"{INT}webhooks.py::an_address_that_became_private_is_refused_when_sending",
    ],
    "T15": [
        f"{INT}resolve.py::restricted_text",
        f"{INT}practice.py::practice_on_restricted_guidance_is_not_named",
        f"{INT}impact.py::a_small_group_shows_nothing_about_anybody",
        f"{U}small_groups.py::nobody_can_work_out_a_small_group",
    ],
    "T16": [
        f"{INT}jobs_uploads.py::one_organisation_cannot_take_every_worker",
        f"{INT}limits_http.py::the_window_slides",
        f"{INT}limits_http.py::a_large_body_is_refused",
    ],
    "T17": [
        f"{INT}cli_seed.py::seed_refuses_in_production",
        f"{U}config.py::production_refuses",
        f"{INT}packages.py::the_gateway_refuses_development_values_in_production",
    ],
    "T18": [f"{S}threats.py::the_pipeline_scans_what_is_shipped"],
    "T19": [f"{INT}client_review.py::a_client_never_sees_anything_internal"],
    "T20": [
        f"{INT}client_review.py::a_new_build_needs_a_new_sign_off",
        f"{INT}client_review.py::the_sign_off_is_tied_to_the_hash_in_the_database",
        f"{INT}client_review.py::nobody_signs_off_what_they_made",
    ],
    "T21": [
        f"{U}strings.py::a_hostile_or_other_file_is_refused",
        f"{INT}localisation.py::a_file_cannot_bring_an_approval_or_touch_new_text",
        f"{INT}localisation.py::a_changed_code_or_value_blocks_approval",
    ],
    "T22": [
        f"{INT}grievance.py::the_form_does_not_tell_whether_a_person_is_known",
        f"{INT}grievance.py::a_wrong_code_says_nothing",
        f"{INT}grievance.py::the_form_is_limited_per_address",
        f"{INT}grievance.py::one_address_cannot_be_flooded_with_receipts",
        f"{INT}grievance.py::another_organisation_sees_nothing",
    ],
    "T23": [
        f"{INT}telemetry.py::a_failed_job_tells_nobody_what_was_in_it",
        f"{INT}telemetry.py::a_failed_request_is_reported_without_its_content",
        f"{INT}telemetry.py::an_unknown_part_of_a_report_is_left_out",
        f"{INT}telemetry.py::lines_of_libraries_are_cleaned",
    ],
    "T24": [
        f"{INT}invoices.py::a_second_person_approves_a_changed_bank_account",
        f"{INT}invoices.py::an_issued_invoice_never_changes",
        f"{INT}invoices.py::what_was_not_on_the_screen_is_not_issued",
    ],
    "T25": [
        f"{INT}support.py::notes_never_reach_the_client",
        f"{INT}support.py::included_work_never_becomes_a_bill",
        f"{INT}support.py::only_the_client_orders_and_only_what_the_screen_showed",
        f"{INT}support.py::without_cover_only_a_danger_can_be_raised",
    ],
    "T26": [
        f"{INT}quality.py::a_serious_defect_stops_the_release_until_it_is_retested",
        f"{INT}quality.py::a_defect_is_closed_by_somebody_else_on_a_newer_build",
        f"{INT}quality.py::only_qa_makes_a_defect_smaller",
        f"{INT}quality.py::the_database_refuses_a_shortcut",
        f"{INT}quality.py::whoever_made_the_application_cannot_check_it",
        f"{INT}quality.py::an_address_that_could_let_somebody_in_is_refused",
    ],
    "T27": [
        f"{INT}together.py::what_the_team_says_never_reaches_the_client",
        f"{INT}together.py::who_gets_a_mail_and_that_it_says_nothing",
        f"{INT}together.py::everybody_writes_only_their_own_hours",
        f"{INT}together.py::closed_hours_never_change",
        f"{INT}together.py::a_second_person_copies_a_lesson_without_the_client",
        f"{INT}together.py::a_lesson_that_points_to_the_client_stays",
        f"{INT}together.py::clients_and_other_clients_get_nothing",
    ],
}


def ids() -> set[str]:
    return {f"{path}::test_{name}" for t in THREATS.values() for path, name in map(_split, t)}


def _split(test: str) -> tuple[str, str]:
    path, _, name = test.partition("::")
    return path, name
