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

Left to the LLM by design (they need judgment this can't provide):
  - No unjustified public access  (is the justification comment adequate?)
  - Least-privilege security groups  (is this CIDR the minimum needed?)
  - Encryption at rest  (needs cross-resource association for S3)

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


def check_hcl(hcl: str, rules: dict) -> list[Finding]:
    """Run every deterministic check and return the combined findings."""
    findings: list[Finding] = []
    findings += check_open_sensitive_ports(hcl, rules)
    findings += check_iam_wildcards(hcl, rules)
    findings += check_hardcoded_credentials(hcl, rules)
    return findings


def is_rejected(findings: list[Finding], rules: dict) -> bool:
    """True if any finding reaches the YAML's rejection threshold."""
    threshold = set(rules.get("rejection_threshold", ["CRITICAL", "HIGH"]))
    return any(f.severity in threshold for f in findings)
