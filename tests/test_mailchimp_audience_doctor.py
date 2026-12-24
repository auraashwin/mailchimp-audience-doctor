import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mailchimp_audience_doctor as doctor

HEADERS = [
    "Email Address", "First Name", "Last Name", "Phone Number",
    "Birthday", "Email Marketing Status", "VIP", "Email Type",
    "Language", "Member Rating", "Opt-in Date", "Opt-in Source",
    "Date Added", "Last Updated", "Tags",
]
BASE = {
    "Email Address": "alice@acme.example.com",
    "First Name": "Alice",
    "Last Name": "Anderson",
    "Phone Number": "+1 415 555 0132",
    "Birthday": "03/14",
    "Email Marketing Status": "Subscribed",
    "VIP": "No",
    "Email Type": "html",
    "Language": "en",
    "Member Rating": "4",
    "Opt-in Date": "2026-03-02",
    "Opt-in Source": "Website form",
    "Date Added": "2026-03-02",
    "Last Updated": "2026-12-09",
    "Tags": "newsletter; customer",
}
SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")


def make_rows(*overrides_list):
    rows = []
    for index, overrides in enumerate(overrides_list):
        row = dict(BASE)
        row.update(overrides)
        rows.append((index + 2, row))
    return rows


def run_audit(*overrides_list, **kwargs):
    mapping = doctor.map_headers(HEADERS)
    return doctor.audit(make_rows(*overrides_list), mapping, **kwargs)


def codes(findings):
    return [f.code for f in findings]


class HeaderTests(unittest.TestCase):
    def test_mailchimp_labels_map(self):
        mapping = doctor.map_headers(HEADERS)
        self.assertEqual(mapping["email"], "Email Address")
        self.assertEqual(mapping["status"], "Email Marketing Status")
        self.assertEqual(mapping["rating"], "Member Rating")
        self.assertEqual(mapping["optin_source"], "Opt-in Source")

    def test_snake_case_maps(self):
        mapping = doctor.map_headers(["email", "first_name", "status", "member_rating"])
        self.assertEqual(mapping["email"], "email")
        self.assertEqual(mapping["status"], "status")

    def test_case_insensitive(self):
        mapping = doctor.map_headers(["EMAIL ADDRESS", "Vip", "TAGS"])
        self.assertEqual(mapping["email"], "EMAIL ADDRESS")
        self.assertEqual(mapping["vip"], "Vip")

    def test_marketing_status_beats_plain_status(self):
        mapping = doctor.map_headers(["Email", "Status", "Email Marketing Status"])
        self.assertEqual(mapping["status"], "Email Marketing Status")

    def test_normalise_header(self):
        self.assertEqual(doctor.normalise_header(" Opt-in Date "), "opt_in_date")


class ParseTests(unittest.TestCase):
    def test_parse_iso_date(self):
        self.assertEqual(doctor.parse_date("2026-12-09"), date(2026, 12, 9))

    def test_parse_iso_datetime(self):
        self.assertEqual(doctor.parse_date("2026-12-09T10:30:00Z"), date(2026, 12, 9))

    def test_parse_us_date(self):
        self.assertEqual(doctor.parse_date("12/09/2026"), date(2026, 12, 9))

    def test_parse_long_date(self):
        self.assertEqual(doctor.parse_date("December 9, 2026"), date(2026, 12, 9))

    def test_parse_epoch_seconds(self):
        self.assertEqual(doctor.parse_date("1765324800"), date(2025, 12, 10))

    def test_parse_garbage(self):
        self.assertIsNone(doctor.parse_date("not a date"))

    def test_parse_blank(self):
        self.assertIsNone(doctor.parse_date(""))

    def test_valid_email(self):
        self.assertTrue(doctor.valid_email("a.b+tag@sub.example.com"))

    def test_invalid_email_no_at(self):
        self.assertFalse(doctor.valid_email("not-an-email"))

    def test_invalid_email_double_dot(self):
        self.assertFalse(doctor.valid_email("a..b@example.com"))

    def test_invalid_email_short_tld(self):
        self.assertFalse(doctor.valid_email("a@example.c"))

    def test_invalid_email_space(self):
        self.assertFalse(doctor.valid_email("a b@example.com"))

    def test_parse_vip_yes(self):
        self.assertTrue(doctor.parse_vip("Yes"))

    def test_parse_vip_no(self):
        self.assertFalse(doctor.parse_vip("no"))

    def test_parse_vip_unknown(self):
        self.assertIsNone(doctor.parse_vip("maybe"))

    def test_parse_rating_ok(self):
        self.assertEqual(doctor.parse_rating("5"), (5, "ok"))

    def test_parse_rating_missing(self):
        self.assertEqual(doctor.parse_rating(""), (None, "missing"))

    def test_parse_rating_too_high(self):
        self.assertEqual(doctor.parse_rating("9"), (None, "bad"))

    def test_parse_rating_fraction(self):
        self.assertEqual(doctor.parse_rating("3.5"), (None, "bad"))

    def test_parse_rating_text(self):
        self.assertEqual(doctor.parse_rating("high"), (None, "bad"))

    def test_phone_international(self):
        self.assertTrue(doctor.valid_phone("+44 20 7946 0958"))

    def test_phone_letters(self):
        self.assertFalse(doctor.valid_phone("call-me"))

    def test_phone_too_short(self):
        self.assertFalse(doctor.valid_phone("12345"))

    def test_phone_us_country_code_normalised(self):
        self.assertEqual(doctor.normalise_phone("+1 (415) 555-0132"), "4155550132")

    def test_split_tags_semicolon_and_comma(self):
        self.assertEqual(doctor.split_tags("a; b, c"), ["a", "b", "c"])

    def test_split_tags_blank(self):
        self.assertEqual(doctor.split_tags(""), [])


class EmailCheckTests(unittest.TestCase):
    def test_clean_row_no_findings(self):
        findings, *_ = run_audit({})
        self.assertEqual(findings, [])

    def test_missing_email_error(self):
        findings, *_ = run_audit({"Email Address": ""})
        self.assertIn("missing_email", codes(findings))
        self.assertEqual(findings[0].severity, "error")

    def test_invalid_email_error(self):
        findings, *_ = run_audit({"Email Address": "nope"})
        self.assertIn("invalid_email", codes(findings))

    def test_duplicate_email_case_folded(self):
        findings, *_ = run_audit({}, {"Email Address": "ALICE@acme.example.com",
                                      "Phone Number": "+1 212 555 0147"})
        self.assertIn("duplicate_email", codes(findings))

    def test_duplicate_plus_tag(self):
        findings, *_ = run_audit({}, {"Email Address": "alice+shop@acme.example.com",
                                      "Phone Number": "+1 212 555 0147"})
        self.assertIn("duplicate_plus_tag", codes(findings))
        self.assertNotIn("duplicate_email", codes(findings))

    def test_plus_tag_alone_is_fine(self):
        findings, *_ = run_audit({"Email Address": "alice+shop@acme.example.com"})
        self.assertNotIn("duplicate_plus_tag", codes(findings))

    def test_domain_typo(self):
        findings, *_ = run_audit({"Email Address": "bob@gmial.com", "First Name": "Bob"})
        self.assertIn("domain_typo", codes(findings))
        typo = [f for f in findings if f.code == "domain_typo"][0]
        self.assertIn("gmail.com", typo.message)

    def test_disposable_domain(self):
        findings, *_ = run_audit({"Email Address": "x@mailinator.com", "First Name": "Xena"})
        self.assertIn("disposable_domain", codes(findings))

    def test_role_address(self):
        findings, *_ = run_audit({"Email Address": "info@acme.example.com"})
        self.assertIn("role_address", codes(findings))

    def test_role_with_plus_tag(self):
        findings, *_ = run_audit({"Email Address": "support+eu@acme.example.com"})
        self.assertIn("role_address", codes(findings))

    def test_test_address(self):
        findings, *_ = run_audit({"Email Address": "test@example.com", "First Name": "Tess"})
        self.assertIn("test_address", codes(findings))

    def test_free_mail_not_flagged(self):
        findings, *_ = run_audit({"Email Address": "alice@gmail.com"})
        self.assertEqual(findings, [])


class StatusTests(unittest.TestCase):
    def test_cleaned_is_error(self):
        findings, *_ = run_audit({"Email Marketing Status": "Cleaned"})
        cleaned = [f for f in findings if f.code == "cleaned_contact"]
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0].severity, "error")

    def test_unsubscribed_not_mailable(self):
        findings, *_ = run_audit({"Email Marketing Status": "Unsubscribed"})
        self.assertIn("not_mailable_contact", codes(findings))

    def test_archived_not_mailable(self):
        findings, *_ = run_audit({"Email Marketing Status": "Archived"})
        self.assertIn("not_mailable_contact", codes(findings))

    def test_non_subscribed_not_mailable(self):
        findings, *_ = run_audit({"Email Marketing Status": "Non-subscribed"})
        self.assertIn("not_mailable_contact", codes(findings))

    def test_missing_status(self):
        findings, *_ = run_audit({"Email Marketing Status": ""})
        self.assertIn("missing_status", codes(findings))

    def test_unknown_status(self):
        findings, *_ = run_audit({"Email Marketing Status": "Pending-ish"})
        self.assertIn("unknown_status", codes(findings))

    def test_status_alias_opted_out(self):
        findings, contacts, *_ = run_audit({"Email Marketing Status": "opted out"})
        self.assertEqual(contacts[0]["status"], "unsubscribed")

    def test_vip_unsubscribed(self):
        findings, *_ = run_audit({"Email Marketing Status": "Unsubscribed", "VIP": "Yes"})
        self.assertIn("vip_not_mailable", codes(findings))

    def test_vip_low_rating(self):
        findings, *_ = run_audit({"VIP": "Yes", "Member Rating": "2"})
        self.assertIn("vip_low_rating", codes(findings))

    def test_vip_high_rating_fine(self):
        findings, *_ = run_audit({"VIP": "Yes", "Member Rating": "5"})
        self.assertEqual(findings, [])

    def test_unknown_vip_value(self):
        findings, *_ = run_audit({"VIP": "perhaps"})
        self.assertIn("unknown_vip_value", codes(findings))


class RatingAndProfileTests(unittest.TestCase):
    def test_lowest_rating(self):
        findings, *_ = run_audit({"Member Rating": "1"})
        self.assertIn("lowest_rating", codes(findings))

    def test_rating_two_not_lowest(self):
        findings, *_ = run_audit({"Member Rating": "2"})
        self.assertNotIn("lowest_rating", codes(findings))

    def test_invalid_rating(self):
        findings, *_ = run_audit({"Member Rating": "9"})
        self.assertIn("invalid_rating", codes(findings))

    def test_missing_rating_subscribed(self):
        findings, *_ = run_audit({"Member Rating": ""})
        self.assertIn("missing_rating", codes(findings))

    def test_missing_rating_unsubscribed_skipped(self):
        findings, *_ = run_audit({"Member Rating": "",
                                  "Email Marketing Status": "Unsubscribed"})
        self.assertNotIn("missing_rating", codes(findings))

    def test_missing_first_name(self):
        findings, *_ = run_audit({"First Name": ""})
        self.assertIn("missing_first_name", codes(findings))

    def test_placeholder_first_name(self):
        findings, *_ = run_audit({"First Name": "Unknown"})
        self.assertIn("placeholder_first_name", codes(findings))

    def test_name_is_email_local_with_digits(self):
        findings, *_ = run_audit({"Email Address": "alice92@acme.example.com",
                                  "First Name": "alice92"})
        self.assertIn("name_is_email_local", codes(findings))

    def test_plain_name_matching_local_is_fine(self):
        findings, *_ = run_audit({})
        self.assertNotIn("name_is_email_local", codes(findings))

    def test_missing_tags(self):
        findings, *_ = run_audit({"Tags": ""})
        self.assertIn("missing_tags", codes(findings))

    def test_duplicate_tag(self):
        findings, *_ = run_audit({"Tags": "newsletter; Newsletter"})
        self.assertIn("duplicate_tag", codes(findings))

    def test_too_many_tags(self):
        findings, *_ = run_audit({"Tags": "; ".join("tag%d" % i for i in range(11))})
        self.assertIn("too_many_tags", codes(findings))

    def test_tag_case_variant_flags_minority_only(self):
        findings, *_ = run_audit(
            {"Tags": "Newsletter"},
            {"Email Address": "bob@beta.example.com", "First Name": "Bob",
             "Phone Number": "+1 212 555 0147", "Tags": "newsletter"},
            {"Email Address": "carol@gamma.example.com", "First Name": "Carol",
             "Phone Number": "+1 312 555 0119", "Tags": "newsletter"},
        )
        variants = [f for f in findings if f.code == "tag_case_variant"]
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0].row, 2)

    def test_missing_language(self):
        findings, *_ = run_audit({"Language": ""})
        self.assertIn("missing_language", codes(findings))

    def test_unknown_language(self):
        findings, *_ = run_audit({"Language": "xx"})
        self.assertIn("unknown_language", codes(findings))

    def test_language_name_accepted(self):
        findings, *_ = run_audit({"Language": "English"})
        self.assertNotIn("unknown_language", codes(findings))

    def test_language_region_code_accepted(self):
        findings, *_ = run_audit({"Language": "en-GB"})
        self.assertNotIn("unknown_language", codes(findings))

    def test_text_only_subscriber(self):
        findings, *_ = run_audit({"Email Type": "text"})
        self.assertIn("text_only_subscriber", codes(findings))

    def test_unknown_email_type(self):
        findings, *_ = run_audit({"Email Type": "carrier pigeon"})
        self.assertIn("unknown_email_type", codes(findings))

    def test_invalid_phone(self):
        findings, *_ = run_audit({"Phone Number": "call me"})
        self.assertIn("invalid_phone", codes(findings))

    def test_duplicate_phone(self):
        findings, *_ = run_audit({}, {"Email Address": "bob@beta.example.com",
                                      "First Name": "Bob"})
        self.assertIn("duplicate_phone", codes(findings))

    def test_same_phone_same_email_is_duplicate_email_only(self):
        findings, *_ = run_audit({}, {})
        self.assertIn("duplicate_email", codes(findings))
        self.assertNotIn("duplicate_phone", codes(findings))

    def test_invalid_birthday(self):
        findings, *_ = run_audit({"Birthday": "sometime in spring"})
        self.assertIn("invalid_birthday", codes(findings))

    def test_birthday_month_day_accepted(self):
        findings, *_ = run_audit({"Birthday": "12/25"})
        self.assertNotIn("invalid_birthday", codes(findings))

    def test_future_birthday(self):
        findings, *_ = run_audit({"Birthday": "2030-01-01"})
        self.assertIn("future_birthday", codes(findings))

    def test_implausible_birthday(self):
        findings, *_ = run_audit({"Birthday": "1880-01-01"})
        self.assertIn("implausible_birthday", codes(findings))


class DateAndConsentTests(unittest.TestCase):
    def test_stale_subscriber(self):
        findings, *_ = run_audit({"Last Updated": "2025-01-01",
                                  "Date Added": "2024-06-01",
                                  "Opt-in Date": "2024-06-01"},
                                 as_of=date(2026, 12, 9))
        self.assertIn("stale_subscriber", codes(findings))

    def test_stale_boundary_inclusive(self):
        # As-of defaults to newest date in file: 2026-12-09.
        findings, *_ = run_audit(
            {},
            {"Email Address": "bob@beta.example.com", "First Name": "Bob",
             "Phone Number": "+1 212 555 0147", "Last Updated": "2026-06-12",
             "Date Added": "2026-01-01", "Opt-in Date": "2026-01-01"},
        )
        stale = [f for f in findings if f.code == "stale_subscriber"]
        self.assertEqual(len(stale), 1)
        self.assertIn("180 days", stale[0].message)

    def test_unsubscribed_not_stale(self):
        findings, *_ = run_audit({"Email Marketing Status": "Unsubscribed",
                                  "Last Updated": "2024-01-01",
                                  "Date Added": "2023-06-01",
                                  "Opt-in Date": "2023-06-01"})
        self.assertNotIn("stale_subscriber", codes(findings))

    def test_as_of_override(self):
        findings, _, as_of, source, _ = run_audit({}, as_of=date(2027, 12, 9))
        self.assertEqual(as_of, date(2027, 12, 9))
        self.assertEqual(source, "--as-of")
        self.assertIn("stale_subscriber", codes(findings))

    def test_missing_optin_date(self):
        findings, *_ = run_audit({"Opt-in Date": ""})
        self.assertIn("missing_optin_date", codes(findings))

    def test_missing_optin_source(self):
        findings, *_ = run_audit({"Opt-in Source": ""})
        self.assertIn("missing_optin_source", codes(findings))

    def test_optin_before_added(self):
        findings, *_ = run_audit({"Opt-in Date": "2026-01-01"})
        self.assertIn("optin_before_added", codes(findings))

    def test_dates_out_of_order(self):
        findings, *_ = run_audit({"Last Updated": "2026-01-01"})
        self.assertIn("dates_out_of_order", codes(findings))

    def test_invalid_date(self):
        findings, *_ = run_audit({"Date Added": "whenever"})
        self.assertIn("invalid_date", codes(findings))

    def test_future_date(self):
        findings, *_ = run_audit(
            {},
            {"Email Address": "bob@beta.example.com", "First Name": "Bob",
             "Phone Number": "+1 212 555 0147", "Date Added": "2027-06-01",
             "Opt-in Date": "2026-03-02", "Last Updated": "2026-12-09"},
        )
        # Newest date becomes 2027-06-01, so use explicit as-of instead.
        findings, *_ = run_audit({"Date Added": "2027-06-01"}, as_of=date(2026, 12, 9))
        self.assertIn("future_date", codes(findings))

    def test_missing_date_added(self):
        findings, *_ = run_audit({"Date Added": ""})
        self.assertIn("missing_date_added", codes(findings))

    def test_bulk_import_smell(self):
        rows = []
        for i in range(10):
            rows.append({
                "Email Address": "user%d@shop%d.example.com" % (i, i),
                "First Name": "User%d" % i,
                "Phone Number": "+1 415 555 01%02d" % i,
                "Opt-in Source": "Import",
                "Date Added": "2026-11-01",
                "Opt-in Date": "2026-11-01",
            })
        findings, *_ = run_audit(*rows)
        self.assertIn("bulk_import_smell", codes(findings))

    def test_bulk_below_threshold_quiet(self):
        rows = []
        for i in range(3):
            rows.append({
                "Email Address": "user%d@shop%d.example.com" % (i, i),
                "First Name": "User%d" % i,
                "Phone Number": "+1 415 555 01%02d" % i,
                "Opt-in Source": "Import",
                "Date Added": "2026-11-01",
                "Opt-in Date": "2026-11-01",
            })
        findings, *_ = run_audit(*rows)
        self.assertNotIn("bulk_import_smell", codes(findings))

    def test_bad_row_extra_cells(self):
        mapping = doctor.map_headers(HEADERS)
        row = dict(BASE)
        row[None] = ["unexpected"]
        findings, *_ = doctor.audit([(2, row)], mapping)
        self.assertIn("bad_row", codes(findings))


class SummaryTests(unittest.TestCase):
    def test_health_score_formula(self):
        findings, contacts, *_ = run_audit({"Email Address": "bad"}, {})
        summary = doctor.summarise(findings, contacts, set())
        # 1 error in 2 contacts: 100 - 100//2 = 50, minus warnings.
        self.assertLessEqual(summary["health_score"], 50)

    def test_cleanup_excludes_subscribed_vip(self):
        findings, contacts, *_ = run_audit(
            {"VIP": "Yes", "Member Rating": "1"})
        summary = doctor.summarise(findings, contacts, set())
        self.assertEqual(summary["cleanup_candidates"], 0)

    def test_cleanup_includes_lowest_rating(self):
        findings, contacts, *_ = run_audit({"Member Rating": "1"})
        summary = doctor.summarise(findings, contacts, set())
        self.assertEqual(summary["cleanup_candidates"], 1)
        self.assertEqual(summary["estimated_mailable_after_cleaning"], 0)

    def test_mailable_counts_unique(self):
        findings, contacts, *_ = run_audit(
            {}, {"Email Address": "ALICE@acme.example.com",
                 "Phone Number": "+1 212 555 0147"})
        summary = doctor.summarise(findings, contacts, set())
        self.assertEqual(summary["mailable"], 1)

    def test_average_rating(self):
        findings, contacts, *_ = run_audit(
            {"Member Rating": "5"},
            {"Email Address": "bob@beta.example.com", "First Name": "Bob",
             "Phone Number": "+1 212 555 0147", "Member Rating": "3"})
        summary = doctor.summarise(findings, contacts, set())
        self.assertEqual(summary["average_rating"], 4.0)

    def test_cleanup_csv_shape(self):
        findings, contacts, *_ = run_audit({"Member Rating": "1"})
        text = doctor.cleanup_csv(contacts)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], ["email", "row", "status", "reasons"])
        self.assertEqual(rows[1][0], "alice@acme.example.com")
        self.assertIn("lowest_rating", rows[1][3])

    def test_render_csv_header(self):
        findings, *_ = run_audit({"Email Address": "bad"})
        text = doctor.render_csv(findings)
        self.assertTrue(text.startswith("severity,code,row,contact,message,fix\n"))

    def test_render_text_mentions_health(self):
        findings, contacts, as_of, source, _ = run_audit({})
        summary = doctor.summarise(findings, contacts, set())
        text = doctor.render_text(findings, summary, as_of, source, 180, 10)
        self.assertIn("Health score: 100/100", text)
        self.assertIn("No findings", text)


    def test_hygiene_breakdown_by_source_and_tag(self):
        findings, contacts, as_of, source, _ = run_audit(
            {"Opt-in Source": "Website form", "Member Rating": "1",
             "Last Updated": "2025-01-01", "Opt-in Date": ""},
            {"Email Address": "bob@beta.example.com",
             "Opt-in Source": "Import", "Member Rating": "3",
             "Last Updated": "2026-12-09", "Tags": "customer"})
        summary = doctor.summarise(findings, contacts, set(doctor.map_headers(HEADERS)))
        self.assertEqual(summary["by_source_hygiene"]["Website form"], {
            "contacts": 1, "stale": 1, "rating_1": 1,
            "missing_consent_proof": 1, "cleanup_candidates": 1})
        self.assertEqual(summary["by_source_hygiene"]["Import"], {
            "contacts": 1, "stale": 0, "rating_1": 0,
            "missing_consent_proof": 0, "cleanup_candidates": 0})
        self.assertEqual(summary["by_tag_hygiene"]["customer"]["contacts"], 2)
        self.assertIn("newsletter", summary["by_tag_hygiene"])
        report = doctor.render_text(findings, summary, as_of, source, 180, 10)
        self.assertIn("Hygiene by opt-in source:", report)
        self.assertIn("Hygiene by top tag:", report)

    def test_hygiene_breakdowns_omitted_without_optional_columns(self):
        mapping = doctor.map_headers(["Email Address", "Email Marketing Status"])
        findings, contacts, *_ = doctor.audit(
            [(2, {"Email Address": "alice@example.com",
                  "Email Marketing Status": "Subscribed"})],
            mapping, as_of=date(2026, 12, 10))
        summary = doctor.summarise(findings, contacts, set(mapping))
        self.assertNotIn("by_source_hygiene", summary)
        self.assertNotIn("by_tag_hygiene", summary)


class CliTests(unittest.TestCase):
    def write_csv(self, rows, headers=HEADERS):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".csv", delete=False, newline="")
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow({h: row.get(h, "") for h in headers})
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = doctor.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_clean_exit_zero(self):
        code, out, _ = self.run_cli([self.write_csv([BASE])])
        self.assertEqual(code, 0)
        self.assertIn("Contacts: 1", out)

    def test_error_exit_one(self):
        row = dict(BASE, **{"Email Address": "bad"})
        code, _, _ = self.run_cli([self.write_csv([row])])
        self.assertEqual(code, 1)

    def test_warning_exit_zero_by_default(self):
        row = dict(BASE, **{"Member Rating": "1"})
        code, _, _ = self.run_cli([self.write_csv([row])])
        self.assertEqual(code, 0)

    def test_strict_fails_on_warning(self):
        row = dict(BASE, **{"Member Rating": "1"})
        code, _, _ = self.run_cli([self.write_csv([row]), "--strict"])
        self.assertEqual(code, 1)

    def test_fail_on_never(self):
        row = dict(BASE, **{"Email Address": "bad"})
        code, _, _ = self.run_cli([self.write_csv([row]), "--fail-on", "never"])
        self.assertEqual(code, 0)

    def test_missing_file_exit_two(self):
        code, _, err = self.run_cli(["/no/such/file.csv"])
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_no_email_column_exit_two(self):
        path = self.write_csv([{"Name": "Alice"}], headers=["Name"])
        code, _, err = self.run_cli([path])
        self.assertEqual(code, 2)
        self.assertIn("no email column", err)

    def test_json_format(self):
        code, out, _ = self.run_cli([self.write_csv([BASE]), "--json"])
        payload = json.loads(out)
        self.assertEqual(payload["tool"], "mailchimp-audience-doctor")
        self.assertEqual(payload["summary"]["contacts"], 1)
        self.assertEqual(payload["findings"], [])

    def test_csv_format(self):
        row = dict(BASE, **{"Email Address": "bad"})
        code, out, _ = self.run_cli([self.write_csv([row]), "--format", "csv"])
        self.assertIn("invalid_email", out)

    def test_cleanup_out_written(self):
        row = dict(BASE, **{"Member Rating": "1"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as handle:
            cleanup_path = handle.name
        self.addCleanup(os.unlink, cleanup_path)
        code, _, _ = self.run_cli([self.write_csv([row]),
                                   "--cleanup-out", cleanup_path])
        with open(cleanup_path) as handle:
            self.assertIn("lowest_rating", handle.read())

    def test_suppress_out_alias(self):
        row = dict(BASE, **{"Member Rating": "1"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as handle:
            cleanup_path = handle.name
        self.addCleanup(os.unlink, cleanup_path)
        code, _, _ = self.run_cli([self.write_csv([row]),
                                   "--suppress-out", cleanup_path])
        self.assertEqual(code, 0)

    def test_out_file(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as handle:
            out_path = handle.name
        self.addCleanup(os.unlink, out_path)
        code, out, _ = self.run_cli([self.write_csv([BASE]), "--out", out_path])
        self.assertEqual(out, "")
        with open(out_path) as handle:
            self.assertIn("Contacts: 1", handle.read())

    def test_bad_as_of_rejected(self):
        with self.assertRaises(SystemExit):
            with redirect_stderr(io.StringIO()):
                doctor.main([self.write_csv([BASE]), "--as-of", "09-12-2026"])

    def test_blank_rows_skipped(self):
        path = self.write_csv([BASE, {h: "" for h in HEADERS}])
        code, out, _ = self.run_cli([path])
        self.assertIn("Contacts: 1", out)

    def test_only_email_column_works(self):
        path = self.write_csv([{"Email Address": "alice@example.com"}],
                              headers=["Email Address"])
        code, out, _ = self.run_cli([path])
        self.assertEqual(code, 0)
        self.assertIn("Contacts: 1", out)


class SampleTests(unittest.TestCase):
    def run_sample(self, name, *extra):
        out = io.StringIO()
        with redirect_stdout(out):
            code = doctor.main([os.path.join(SAMPLES, name)] + list(extra))
        return code, out.getvalue()

    def test_clean_sample(self):
        code, out = self.run_sample("clean.csv")
        self.assertEqual(code, 0)
        self.assertIn("Contacts: 8", out)
        self.assertIn("Health score: 100/100", out)
        self.assertIn("Errors: 0  Warnings: 0", out)

    def test_warnings_only_sample(self):
        code, out = self.run_sample("warnings-only.csv")
        self.assertEqual(code, 0)
        self.assertIn("Errors: 0  Warnings: 13", out)
        self.assertIn("Health score: 68/100", out)

    def test_warnings_only_strict_fails(self):
        code, _ = self.run_sample("warnings-only.csv", "--strict")
        self.assertEqual(code, 1)

    def test_messy_sample(self):
        code, out = self.run_sample("sample.csv")
        self.assertEqual(code, 1)
        self.assertIn("Contacts: 24", out)
        self.assertIn("Errors: 5  Warnings: 22", out)
        self.assertIn("Health score: 61/100", out)
        self.assertIn("Cleanup candidates: 11", out)
        self.assertIn("Estimated mailable after cleaning: 10", out)


if __name__ == "__main__":
    unittest.main()
