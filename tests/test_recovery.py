"""Tests for the failure-recovery helpers.

These import only ``recovery`` — no crewai, MCP, or settings — so they run
fast and need no env vars or Docker.
"""

from recovery import build_retry_request, execution_failed


class TestExecutionFailed:
    def test_detects_failed_apply_status(self):
        report = "Workspace: ec2-dev\nApply status: failed\nNext steps: fix it"
        assert execution_failed(report) is True

    def test_detects_init_failure_from_tool_output(self):
        assert execution_failed("INIT FAILED (exit 1):\nno backend") is True

    def test_detects_terraform_error_diagnostic(self):
        assert execution_failed("Error: Invalid instance type 't9.mega'") is True

    def test_case_insensitive(self):
        assert execution_failed("APPLY STATUS: FAILED") is True

    def test_clean_success_is_not_a_failure(self):
        report = (
            "Workspace: ec2-dev\n"
            "Plan: 1 to add, 0 to change\n"
            "Apply status: succeeded\n"
            "Outputs: instance_id = i-0abc\n"
            "Next steps: none — the plan applied with no errors"
        )
        assert execution_failed(report) is False

    def test_skipped_without_error_is_not_a_failure(self):
        report = "Apply status: skipped\nNext steps: awaiting VCS setup"
        assert execution_failed(report) is False

    def test_empty_is_not_a_failure(self):
        assert execution_failed("") is False
        assert execution_failed(None) is False


class TestBuildRetryRequest:
    def test_includes_original_request_and_error(self):
        out = build_retry_request(
            "Create a private EC2 instance",
            'resource "aws_instance" "web" { instance_type = "t9.mega" }',
            "Error: Invalid instance type 't9.mega'",
        )
        assert "Create a private EC2 instance" in out
        assert "t9.mega" in out
        assert "Error: Invalid instance type" in out

    def test_truncates_long_output_but_keeps_the_tail(self):
        # The real error sits at the very end of a long log.
        long_output = ("noise\n" * 5000) + "Error: the real problem"
        out = build_retry_request("req", "hcl", long_output)
        assert "Error: the real problem" in out
        assert "truncated" in out

    def test_handles_missing_pieces(self):
        out = build_retry_request("req", "", "")
        assert "no HCL captured" in out
        assert "no output captured" in out
