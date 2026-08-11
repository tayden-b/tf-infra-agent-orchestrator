"""Fixture matrix for the deterministic compliance checker.

Each rule gets HCL snippets that should pass and snippets that should fail,
asserted with no LLM call.  The rules dict is a small stand-in matching the
shape of config/compliance_rules.yaml; the integration test at the bottom
runs the same checks against the real YAML loaded from disk.
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("OPENAI_API_KEY", "sk-test-placeholder")
os.environ.setdefault("TFE_TOKEN", "test-token-placeholder")
os.environ.setdefault("HCP_ORG", "test-org-placeholder")

from agents.compliance_checker import (  # noqa: E402
    check_encryption_at_rest,
    check_hardcoded_credentials,
    check_hcl,
    check_iam_wildcards,
    check_open_sensitive_ports,
    check_required_tags,
    is_rejected,
)
from config.settings import Settings  # noqa: E402

STATIC_SITE = (Path(__file__).parent / "fixtures" / "static_site.tf").read_text()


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


_ALL_TAGS = """
  tags = {
    Environment = "prod"
    ManagedBy   = "terraform"
    Purpose     = "demo"
  }
"""


def _resource(rtype, body=""):
    return f'resource "{rtype}" "r" {{\n{body}\n}}'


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
# Required tags
# ---------------------------------------------------------------------------
class TestRequiredTags:
    def test_resource_with_all_tags_passes(self, rules):
        assert check_required_tags(_resource("aws_instance", _ALL_TAGS), rules) == []

    def test_resource_missing_a_tag_is_flagged(self, rules):
        body = '  tags = {\n    Environment = "prod"\n    ManagedBy = "tf"\n  }'
        findings = check_required_tags(_resource("aws_instance", body), rules)
        assert len(findings) == 1
        assert findings[0].severity == "MEDIUM"

    def test_resource_with_no_tags_block_is_flagged(self, rules):
        assert len(check_required_tags(_resource("aws_instance"), rules)) == 1

    def test_only_the_untagged_resource_is_flagged(self, rules):
        hcl = _resource("aws_instance", _ALL_TAGS) + "\n" + _resource("aws_ebs_volume")
        assert len(check_required_tags(hcl, rules)) == 1

    def test_missing_tags_alone_does_not_reject(self, rules):
        findings = check_required_tags(_resource("aws_instance"), rules)
        assert is_rejected(findings, rules) is False  # MEDIUM is below threshold


# ---------------------------------------------------------------------------
# Encryption at rest (EBS / RDS only)
# ---------------------------------------------------------------------------
class TestEncryptionAtRest:
    def test_encrypted_ebs_passes(self, rules):
        body = "  encrypted = true" + _ALL_TAGS
        assert check_encryption_at_rest(_resource("aws_ebs_volume", body), rules) == []

    def test_unencrypted_ebs_is_flagged(self, rules):
        findings = check_encryption_at_rest(_resource("aws_ebs_volume", "  size = 100"), rules)
        assert len(findings) == 1
        assert findings[0].severity == "HIGH"

    def test_encrypted_rds_passes(self, rules):
        body = "  storage_encrypted = true"
        assert check_encryption_at_rest(_resource("aws_db_instance", body), rules) == []

    def test_unencrypted_rds_is_flagged(self, rules):
        assert len(check_encryption_at_rest(_resource("aws_db_instance"), rules)) == 1

    def test_s3_bucket_is_not_this_checks_concern(self, rules):
        # S3 encryption lives in a separate resource — left to the LLM validator
        assert check_encryption_at_rest(_resource("aws_s3_bucket"), rules) == []

    def test_non_storage_resource_is_ignored(self, rules):
        assert check_encryption_at_rest(_resource("aws_instance"), rules) == []


# ---------------------------------------------------------------------------
# Second resource pattern: S3 + CloudFront static site
# ---------------------------------------------------------------------------
class TestStaticSitePattern:
    @pytest.mark.parametrize(
        "rtype",
        [
            "aws_s3_bucket_policy",
            "aws_s3_bucket_public_access_block",
            "aws_cloudfront_origin_access_control",
            "aws_route53_record",
            "aws_route_table_association",
        ],
    )
    def test_untaggable_resource_is_not_flagged(self, rules, rtype):
        # these types have no tags argument, so demanding tags is a false positive
        assert check_required_tags(_resource(rtype), rules) == []

    @pytest.mark.parametrize(
        "rtype", ["aws_s3_bucket", "aws_cloudfront_distribution", "aws_route53_zone"]
    )
    def test_taggable_resource_in_the_pattern_is_still_flagged(self, rules, rtype):
        assert len(check_required_tags(_resource(rtype), rules)) == 1

    def test_the_static_site_fixture_is_clean(self, rules):
        assert check_hcl(STATIC_SITE, rules) == []

    def test_the_static_site_fixture_is_clean_against_the_real_yaml(self):
        real = Settings().compliance_rules
        findings = check_hcl(STATIC_SITE, real)
        assert findings == []
        assert is_rejected(findings, real) is False

    def test_a_public_bucket_policy_still_trips_the_iam_wildcard_rule(self, rules):
        policy = """
        resource "aws_s3_bucket_policy" "site" {
          policy = jsonencode({
            Statement = [{
              Effect    = "Allow"
              Principal = "*"
              Action    = ["*"]
            }]
          })
        }
        """
        assert len(check_iam_wildcards(policy, rules)) == 1


# ---------------------------------------------------------------------------
# Aggregation + rejection threshold
# ---------------------------------------------------------------------------
class TestAggregation:
    def test_clean_config_has_no_findings(self, rules):
        clean = f"""
        resource "aws_security_group" "sg" {{
          ingress {{
            from_port   = 22
            to_port     = 22
            cidr_blocks = ["10.0.0.0/16"]
          }}
        {_ALL_TAGS}
        }}
        """
        findings = check_hcl(clean, rules)
        assert findings == []
        assert is_rejected(findings, rules) is False

    def test_multiple_violations_across_rules_all_reported(self, rules):
        dirty = """
        resource "aws_security_group" "sg" {
          ingress {
            from_port   = 22
            to_port     = 22
            cidr_blocks = ["0.0.0.0/0"]
          }
          api_key = "AKIA123"
        }
        resource "aws_iam_policy" "p" {
          Action = "*"
        }
        resource "aws_ebs_volume" "v" {
          size = 100
        }
        """
        findings = check_hcl(dirty, rules)
        names = {f.rule for f in findings}
        assert names == {
            "No open ingress on sensitive ports",
            "No hardcoded credentials",
            "Minimal IAM permissions",
            "Required tags",
            "Encryption at rest",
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
