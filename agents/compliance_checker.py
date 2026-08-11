"""Deterministic, LLM-free compliance checks over Terraform HCL text.

At runtime the Validator agent evaluates policy with an LLM (see
agents/validator.py).  That is the right tool for the judgment-based rules,
but it makes the mechanically-decidable rules impossible to unit-test without
an API call.  This module re-implements the text-decidable subset of the same
policy (config/compliance_rules.yaml) with plain regex, so those rules can be
asserted against fixture HCL in CI with no LLM involved.

Covered here (the rules a static reader can decide from the text alone):
  - No open ingress on sensitive ports  (CRITICAL)
  - Minimal IAM permissions / no wildcards  (HIGH)
  - No hardcoded credentials  (CRITICAL)
  - Required tags on every taggable resource  (MEDIUM)
  - Encryption at rest for EBS and RDS  (HIGH)

Left to the LLM by design (they need judgment this can't provide):
  - No unjustified public access  (is the justification comment adequate?)
  - Least-privilege security groups  (is this CIDR the minimum needed?)
  - Encryption at rest for S3  (needs cross-resource association to the
    aws_s3_bucket_server_side_encryption_configuration resource)

Severities and the blocked-port list are read from the rules dict so this
stays in step with the YAML rather than hardcoding a second copy of policy.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str


# ingress blocks don't nest braces, so a non-greedy body capture is enough
_INGRESS_BLOCK = re.compile(r"ingress\s*=?\s*\{([^{}]*)\}", re.DOTALL)
_FROM_PORT = re.compile(r"from_port\s*=\s*(\d+)")
_TO_PORT = re.compile(r"to_port\s*=\s*(\d+)")
_OPEN_CIDR = re.compile(r"0\.0\.0\.0/0|::/0")

# Action/Resource set to "*" either as a bare string or a single-item list,
# in HCL (=) or JSON policy (:) form.
_IAM_WILDCARD = re.compile(
    r'"?(?:Action|Resource)"?\s*[=:]\s*(?:"\*"|\[\s*"\*"\s*\])'
)

# key = "literal" — flag only literal string values, not var/interpolation refs
_SECRET_ASSIGN = re.compile(
    r'(password|secret|secret_key|access_key|api_key|token|private_key)'
    r'\s*=\s*"([^"]+)"',
    re.IGNORECASE,
)

_RESOURCE_HEADER = re.compile(r'resource\s+"([^"]+)"\s+"[^"]+"\s*\{')
_TAGS_BLOCK = re.compile(r"tags\s*=\s*\{([^{}]*)\}", re.DOTALL)

# Resource types with no `tags` argument at all — association, attachment, and
# sub-configuration resources. Requiring tags on these would flag a config for
# omitting something Terraform would reject. The S3/CloudFront/Route53 entries
# are what a static site is mostly made of, so without this the second pattern
# reads as a wall of tag findings.
_UNTAGGABLE = {
    "aws_route",
    "aws_route_table_association",
    "aws_security_group_rule",
    "aws_volume_attachment",
    "aws_iam_role_policy",
    "aws_iam_role_policy_attachment",
    "aws_iam_policy_attachment",
    "aws_s3_bucket_policy",
    "aws_s3_bucket_public_access_block",
    "aws_s3_bucket_ownership_controls",
    "aws_s3_bucket_versioning",
    "aws_s3_bucket_website_configuration",
    "aws_s3_bucket_server_side_encryption_configuration",
    "aws_cloudfront_origin_access_control",
    "aws_cloudfront_origin_access_identity",
    "aws_cloudfront_cache_policy",
    "aws_cloudfront_response_headers_policy",
    "aws_acm_certificate_validation",
    "aws_route53_record",
}

# resource type -> the attribute that must be present for encryption at rest
_ENCRYPTION_ATTR = {
    "aws_ebs_volume": re.compile(r"encrypted\s*=\s*true"),
    "aws_db_instance": re.compile(r"storage_encrypted\s*=\s*true"),
}


def _severity(rules: dict, check_name: str, default: str) -> str:
    for check in rules.get("security_checks", []):
        if check.get("name") == check_name:
            return check.get("severity", default)
    return default


def _blocked_ports(rules: dict) -> list[int]:
    for check in rules.get("security_checks", []):
        if "blocked_ports" in check:
            return [int(p) for p in check["blocked_ports"]]
    return []


def _resource_blocks(hcl: str) -> list[tuple[str, str]]:
    """Return (resource_type, body) for each top-level resource block.

    Walks braces to find each block's extent, so nested blocks (ingress,
    tags, ...) stay with their parent. Good enough for policy checks; it
    doesn't try to honour braces that appear inside string literals.
    """
    blocks: list[tuple[str, str]] = []
    for header in _RESOURCE_HEADER.finditer(hcl):
        rtype = header.group(1)
        depth = 0
        open_brace = header.end() - 1
        i = open_brace
        while i < len(hcl):
            if hcl[i] == "{":
                depth += 1
            elif hcl[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        blocks.append((rtype, hcl[open_brace + 1 : i]))
    return blocks


def check_open_sensitive_ports(hcl: str, rules: dict) -> list[Finding]:
    """Flag ingress on a blocked port that is open to 0.0.0.0/0 or ::/0."""
    blocked = _blocked_ports(rules)
    severity = _severity(rules, "No open ingress on sensitive ports", "CRITICAL")
    findings: list[Finding] = []
    for body in _INGRESS_BLOCK.findall(hcl):
        if not _OPEN_CIDR.search(body):
            continue
        from_match = _FROM_PORT.search(body)
        to_match = _TO_PORT.search(body)
        if not from_match:
            continue
        low = int(from_match.group(1))
        high = int(to_match.group(1)) if to_match else low
        if any(low <= port <= high for port in blocked):
            findings.append(Finding("No open ingress on sensitive ports", severity))
    return findings


def check_iam_wildcards(hcl: str, rules: dict) -> list[Finding]:
    """Flag IAM Action/Resource wildcards ("*")."""
    severity = _severity(rules, "Minimal IAM permissions", "HIGH")
    if _IAM_WILDCARD.search(hcl):
        return [Finding("Minimal IAM permissions", severity)]
    return []


def check_hardcoded_credentials(hcl: str, rules: dict) -> list[Finding]:
    """Flag secret-like keys assigned a literal string (not a var reference)."""
    severity = _severity(rules, "No hardcoded credentials", "CRITICAL")
    for _key, value in _SECRET_ASSIGN.findall(hcl):
        if "${" in value:  # interpolation, e.g. "${var.db_password}" — allowed
            continue
        return [Finding("No hardcoded credentials", severity)]
    return []


def check_required_tags(hcl: str, rules: dict) -> list[Finding]:
    """Flag any resource whose tags block omits a required tag.

    Resource types that don't accept tags are skipped. Per the validator's
    policy, missing required tags is a MEDIUM finding — below the rejection
    threshold, so it warns rather than blocks.
    """
    required = rules.get("required_tags", [])
    findings: list[Finding] = []
    for rtype, body in _resource_blocks(hcl):
        if rtype in _UNTAGGABLE:
            continue
        tags_match = _TAGS_BLOCK.search(body)
        tags_text = tags_match.group(1) if tags_match else ""
        missing = [
            tag
            for tag in required
            if not re.search(rf"\b{re.escape(tag)}\b", tags_text)
        ]
        if missing:
            findings.append(Finding("Required tags", "MEDIUM"))
    return findings


def check_encryption_at_rest(hcl: str, rules: dict) -> list[Finding]:
    """Flag EBS/RDS resources that don't enable encryption at rest.

    S3 is intentionally not checked here — its encryption lives in a separate
    aws_s3_bucket_server_side_encryption_configuration resource, which needs
    cross-resource association the LLM validator is better placed to judge.
    """
    severity = _severity(rules, "Encryption at rest", "HIGH")
    findings: list[Finding] = []
    for rtype, body in _resource_blocks(hcl):
        attr = _ENCRYPTION_ATTR.get(rtype)
        if attr and not attr.search(body):
            findings.append(Finding("Encryption at rest", severity))
    return findings


def check_hcl(hcl: str, rules: dict) -> list[Finding]:
    """Run every deterministic check and return the combined findings."""
    findings: list[Finding] = []
    findings += check_open_sensitive_ports(hcl, rules)
    findings += check_iam_wildcards(hcl, rules)
    findings += check_hardcoded_credentials(hcl, rules)
    findings += check_required_tags(hcl, rules)
    findings += check_encryption_at_rest(hcl, rules)
    return findings


def is_rejected(findings: list[Finding], rules: dict) -> bool:
    """True if any finding reaches the YAML's rejection threshold."""
    threshold = set(rules.get("rejection_threshold", ["CRITICAL", "HIGH"]))
    return any(f.severity in threshold for f in findings)
