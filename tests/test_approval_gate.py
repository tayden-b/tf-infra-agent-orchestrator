"""Tests for the approval-gate helpers.

These import only ``approval`` — no crewai, MCP, or settings — so they run
fast and need no env vars or Docker.
"""

from approval import extract_hcl, format_plan_summary, parse_validation_status


class TestParseValidationStatus:
    def test_reads_approved(self):
        assert parse_validation_status("Status: APPROVED\nNo issues.") == "APPROVED"

    def test_reads_rejected(self):
        assert parse_validation_status("Status: REJECTED\n1 CRITICAL.") == "REJECTED"

    def test_rejected_wins_when_both_appear(self):
        # An "APPROVED" heading above a later rejection must not wave it through.
        report = "Format: APPROVED or REJECTED\nStatus: REJECTED"
        assert parse_validation_status(report) == "REJECTED"

    def test_case_insensitive(self):
        assert parse_validation_status("status: approved") == "APPROVED"

    def test_unknown_when_no_verdict(self):
        assert parse_validation_status("The plan looks fine to me.") == "UNKNOWN"

    def test_unknown_on_empty(self):
        assert parse_validation_status("") == "UNKNOWN"
        assert parse_validation_status(None) == "UNKNOWN"


class TestExtractHcl:
    def test_pulls_fenced_block(self):
        plan = 'Here you go:\n```hcl\nresource "aws_vpc" "main" {}\n```\nDone.'
        assert extract_hcl(plan) == 'resource "aws_vpc" "main" {}'

    def test_falls_back_to_raw_when_unfenced(self):
        plan = 'resource "aws_s3_bucket" "b" {}'
        assert extract_hcl(plan) == 'resource "aws_s3_bucket" "b" {}'

    def test_handles_unterminated_fence(self):
        plan = '```hcl\nresource "aws_vpc" "main" {}'
        assert extract_hcl(plan) == 'resource "aws_vpc" "main" {}'

    def test_empty_returns_empty(self):
        assert extract_hcl("") == ""


class TestFormatPlanSummary:
    def test_includes_status_hcl_and_report(self):
        plan = '```hcl\nresource "aws_vpc" "main" {}\n```'
        report = "Status: APPROVED\nNo blocking issues."
        summary = format_plan_summary(plan, report)
        assert "APPROVED" in summary
        assert 'resource "aws_vpc" "main" {}' in summary
        assert "No blocking issues." in summary

    def test_placeholders_when_pieces_missing(self):
        summary = format_plan_summary("", "")
        assert "UNKNOWN" in summary
        assert "no HCL" in summary
        assert "no report" in summary
