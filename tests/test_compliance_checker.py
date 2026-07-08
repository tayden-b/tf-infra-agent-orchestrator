"""Fixture matrix for the deterministic compliance checker.

Each rule gets HCL snippets that should pass and snippets that should fail,
asserted with no LLM call.  The rules dict is a small stand-in matching the
shape of config/compliance_rules.yaml; the integration test at the bottom
runs the same checks against the real YAML loaded from disk.
"""

import os

import pytest

os.environ.setdefault("OPENAI_API_KEY", "sk-test-placeholder")
os.environ.setdefault("TFE_TOKEN", "test-token-placeholder")
os.environ.setdefault("HCP_ORG", "test-org-placeholder")

from agents.compliance_checker import (  # noqa: E402
    check_hardcoded_credentials,
    check_hcl,
    check_iam_wildcards,
    check_open_sensitive_ports,
    is_rejected,
)
from config.settings import Settings  # noqa: E402


@pytest.fixture
def rules():
    return {
        "required_tags": ["Environment", "ManagedBy", "Purpose"],
        "security_checks": [
            {"name": "No hardcoded credentials", "severity": "CRITICAL"},
            {
                "name": "No open ingress on sensitive ports",
                "severity": "CRITICAL",
                "blocked_ports": [22, 3389, 3306, 5432],
            },
            {"name": "Minimal IAM permissions", "severity": "HIGH"},
        ],
        "severity_levels": {"CRITICAL": "x", "HIGH": "y", "MEDIUM": "z", "LOW": "w"},
        "rejection_threshold": ["CRITICAL", "HIGH"],
    }


def _ingress(port, cidr):
    return f"""
    resource "aws_security_group" "sg" {{
      ingress {{
        from_port   = {port}
        to_port     = {port}
        protocol    = "tcp"
        cidr_blocks = ["{cidr}"]
      }}
    }}
    """


# ---------------------------------------------------------------------------
# No open ingress on sensitive ports
# ---------------------------------------------------------------------------
class TestSensitivePorts:
    @pytest.mark.parametrize("port", [22, 3389, 3306, 5432])
    def test_blocked_port_open_to_world_is_flagged(self, rules, port):
        findings = check_open_sensitive_ports(_ingress(port, "0.0.0.0/0"), rules)
        assert len(findings) == 1
        assert findings[0].severity == "CRITICAL"

    def test_ipv6_any_is_flagged(self, rules):
        findings = check_open_sensitive_ports(_ingress(22, "::/0"), rules)
        assert len(findings) == 1

    @pytest.mark.parametrize("cidr", ["10.0.1.0/24", "172.16.0.0/12", "192.168.1.0/24"])
    def test_private_cidr_on_blocked_port_passes(self, rules, cidr):
        # the YAML calls this out explicitly: port 22 from a private range is fine
        assert check_open_sensitive_ports(_ingress(22, cidr), rules) == []

    def test_non_sensitive_port_open_to_world_passes(self, rules):
        # 443 is not in blocked_ports, so world-open HTTPS is not this rule's concern
        assert check_open_sensitive_ports(_ingress(443, "0.0.0.0/0"), rules) == []

    def test_wide_port_range_covering_ssh_is_flagged(self, rules):
        hcl = """
        ingress {
          from_port   = 0
          to_port     = 65535
          cidr_blocks = ["0.0.0.0/0"]
        }
        """
        assert len(check_open_sensitive_ports(hcl, rules)) == 1


# ---------------------------------------------------------------------------
# Minimal IAM permissions
# ---------------------------------------------------------------------------
class TestIamWildcards:
    def test_wildcard_action_string_is_flagged(self, rules):
        assert check_iam_wildcards('Action = "*"', rules)

    def test_wildcard_resource_json_form_is_flagged(self, rules):
        assert check_iam_wildcards('"Resource": "*"', rules)

    def test_wildcard_in_list_is_flagged(self, rules):
        assert check_iam_wildcards('Action = ["*"]', rules)

    def test_scoped_action_passes(self, rules):
        assert check_iam_wildcards('Action = ["s3:GetObject"]', rules) == []


# ---------------------------------------------------------------------------
# No hardcoded credentials
# ---------------------------------------------------------------------------
class TestHardcodedCredentials:
    @pytest.mark.parametrize("key", ["password", "secret_key", "api_key", "token"])
    def test_literal_secret_is_flagged(self, rules, key):
        assert check_hardcoded_credentials(f'{key} = "hunter2"', rules)

    def test_variable_reference_passes(self, rules):
        assert check_hardcoded_credentials('password = var.db_password', rules) == []

    def test_interpolated_reference_passes(self, rules):
        assert check_hardcoded_credentials('password = "${var.db_password}"', rules) == []


# ---------------------------------------------------------------------------
# Aggregation + rejection threshold
# ---------------------------------------------------------------------------
class TestAggregation:
    def test_clean_config_has_no_findings(self, rules):
        clean = _ingress(22, "10.0.0.0/16") + '\npassword = var.pw\nAction = ["s3:GetObject"]'
        findings = check_hcl(clean, rules)
        assert findings == []
        assert is_rejected(findings, rules) is False

    def test_multiple_violations_all_reported(self, rules):
        dirty = _ingress(22, "0.0.0.0/0") + '\nAction = "*"\napi_key = "AKIA123"'
        findings = check_hcl(dirty, rules)
        names = {f.rule for f in findings}
        assert names == {
            "No open ingress on sensitive ports",
            "Minimal IAM permissions",
            "No hardcoded credentials",
        }
        assert is_rejected(findings, rules) is True


# ---------------------------------------------------------------------------
# Integration: run against the real compliance_rules.yaml
# ---------------------------------------------------------------------------
class TestAgainstRealRules:
    def test_real_yaml_flags_open_ssh(self):
        real = Settings().compliance_rules
        findings = check_open_sensitive_ports(_ingress(22, "0.0.0.0/0"), real)
        assert len(findings) == 1
        assert is_rejected(findings, real) is True

    def test_real_yaml_allows_private_ssh(self):
        real = Settings().compliance_rules
        assert check_open_sensitive_ports(_ingress(22, "10.0.1.0/24"), real) == []
