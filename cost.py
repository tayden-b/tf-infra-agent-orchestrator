"""Rough monthly cost estimate for a generated Terraform config.

Like ``approval`` and ``recovery``, this module is pure text-in/text-out: no
crewai, MCP, settings, or network. The estimate is produced from the HCL
itself so the operator sees a number in the approval summary before they
confirm, rather than finding out from the AWS bill.

Infracost was the other option and would be more accurate, but it wants a
binary, an API key, and a `terraform plan` — none of which exist at the point
the gate runs. A static price table gets the order of magnitude right with
nothing to install, which is what "is this $8/month or $800/month?" needs.

What it does not do: reserved/spot pricing, regions other than us-east-1,
data transfer, request charges, or `for_each`. A literal `count = N`
multiplies a line item; anything it can't price is listed and excluded from
the total rather than silently counted as zero.
"""

import re
from dataclasses import dataclass

HOURS_PER_MONTH = 730

# us-east-1 on-demand, USD/hour. Approximate, hand-maintained (2026-08).
_INSTANCE_HOURLY = {
    "t3.nano": 0.0052,
    "t3.micro": 0.0104,
    "t3.small": 0.0208,
    "t3.medium": 0.0416,
    "t3.large": 0.0832,
    "t2.micro": 0.0116,
    "t2.small": 0.023,
    "t2.medium": 0.0464,
    "m5.large": 0.096,
    "m5.xlarge": 0.192,
    "c5.large": 0.085,
}

_DB_HOURLY = {
    "db.t3.micro": 0.017,
    "db.t3.small": 0.034,
    "db.t3.medium": 0.068,
    "db.m5.large": 0.171,
}

# USD per GB-month for attached storage.
_EBS_GB_MONTH = {"gp2": 0.10, "gp3": 0.08, "io1": 0.125, "standard": 0.05}
_RDS_GB_MONTH = 0.115

# Resources billed at a flat hourly rate regardless of configuration.
_FLAT_HOURLY = {"aws_nat_gateway": 0.045, "aws_eip": 0.005, "aws_lb": 0.0225}

# Resources billed a flat amount per month regardless of configuration.
_FLAT_MONTHLY = {"aws_route53_zone": 0.50}

# Networking/IAM/CDN scaffolding that costs nothing to exist.
_FREE_TYPES = {
    "aws_vpc",
    "aws_subnet",
    "aws_security_group",
    "aws_security_group_rule",
    "aws_internet_gateway",
    "aws_route",
    "aws_route_table",
    "aws_route_table_association",
    "aws_key_pair",
    "aws_iam_role",
    "aws_iam_policy",
    "aws_iam_role_policy_attachment",
    "aws_iam_instance_profile",
    "aws_db_subnet_group",
    "aws_volume_attachment",
    "aws_acm_certificate",
    "aws_acm_certificate_validation",
    "aws_route53_record",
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
}

# Priced entirely by usage, so the config text can't produce a number. Named
# individually because on a static site these two carry the whole bill and
# "usage-based" alone doesn't say which usage.
_USAGE_DETAIL = {
    "aws_s3_bucket": "storage + requests, usage-based",
    "aws_cloudfront_distribution": "transfer + requests, usage-based",
}

_RESOURCE_HEADER = re.compile(r'resource\s+"([^"]+)"\s+"([^"]+)"\s*\{')
_INSTANCE_TYPE = re.compile(r'instance_type\s*=\s*"([^"]+)"')
_INSTANCE_CLASS = re.compile(r'instance_class\s*=\s*"([^"]+)"')
_VOLUME_TYPE = re.compile(r'(?:volume_type|storage_type)\s*=\s*"([^"]+)"')
_SIZE = re.compile(r"\bsize\s*=\s*(\d+)")
_ALLOCATED_STORAGE = re.compile(r"allocated_storage\s*=\s*(\d+)")
_COUNT = re.compile(r"\bcount\s*=\s*(\d+)")


@dataclass(frozen=True)
class LineItem:
    """One resource's contribution. ``monthly_usd`` is None when unpriced."""

    address: str
    detail: str
    monthly_usd: float | None


def _resources(hcl: str) -> list[tuple[str, str, str]]:
    """Return (type, name, body) per top-level resource block.

    Walks braces so nested blocks (tags, ingress, ...) stay with their parent.
    """
    found: list[tuple[str, str, str]] = []
    for header in _RESOURCE_HEADER.finditer(hcl or ""):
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
        found.append((header.group(1), header.group(2), hcl[open_brace + 1 : i]))
    return found


def _price_one(rtype: str, body: str) -> tuple[str, float | None]:
    """Return (detail, monthly cost) for a single resource body."""
    if rtype in _FREE_TYPES:
        return "no charge", 0.0

    if rtype in _FLAT_HOURLY:
        return "hourly", _FLAT_HOURLY[rtype] * HOURS_PER_MONTH

    if rtype in _FLAT_MONTHLY:
        return "flat monthly", _FLAT_MONTHLY[rtype]

    if rtype == "aws_instance":
        match = _INSTANCE_TYPE.search(body)
        size = match.group(1) if match else "unspecified"
        rate = _INSTANCE_HOURLY.get(size)
        return size, None if rate is None else rate * HOURS_PER_MONTH

    if rtype == "aws_ebs_volume":
        vtype_match = _VOLUME_TYPE.search(body)
        vtype = vtype_match.group(1) if vtype_match else "gp3"
        size_match = _SIZE.search(body)
        gb = int(size_match.group(1)) if size_match else 0
        rate = _EBS_GB_MONTH.get(vtype)
        detail = f"{vtype}, {gb} GB"
        return detail, None if rate is None or not gb else rate * gb

    if rtype == "aws_db_instance":
        class_match = _INSTANCE_CLASS.search(body)
        db_class = class_match.group(1) if class_match else "unspecified"
        storage_match = _ALLOCATED_STORAGE.search(body)
        gb = int(storage_match.group(1)) if storage_match else 0
        rate = _DB_HOURLY.get(db_class)
        detail = f"{db_class}, {gb} GB" if gb else db_class
        if rate is None:
            return detail, None
        return detail, rate * HOURS_PER_MONTH + gb * _RDS_GB_MONTH

    return _USAGE_DETAIL.get(rtype, "usage-based"), None


def estimate(hcl: str) -> list[LineItem]:
    """Price every resource in the config, in the order they appear."""
    items: list[LineItem] = []
    for rtype, name, body in _resources(hcl):
        detail, monthly = _price_one(rtype, body)
        count_match = _COUNT.search(body)
        count = int(count_match.group(1)) if count_match else 1
        if count != 1:
            detail = f"{detail} x{count}"
            monthly = None if monthly is None else monthly * count
        items.append(LineItem(f"{rtype}.{name}", detail, monthly))
    return items


def total(items: list[LineItem]) -> float:
    """Sum the priced line items; unpriced ones are excluded, not zeroed."""
    return sum(item.monthly_usd for item in items if item.monthly_usd is not None)


def format_cost_estimate(hcl: str) -> str:
    """Render the estimate as the block that goes into the approval summary."""
    items = estimate(hcl)
    if not items:
        return "Estimated monthly cost: (no resources found to price)"

    lines = ["Estimated monthly cost (us-east-1 on-demand, rough):"]
    for item in items:
        amount = (
            "not priced" if item.monthly_usd is None else f"${item.monthly_usd:,.2f}"
        )
        lines.append(f"  {item.address} ({item.detail}): {amount}")
    lines.append(f"  Total of priced items: ${total(items):,.2f}/month")

    unpriced = [item.address for item in items if item.monthly_usd is None]
    if unpriced:
        lines.append(f"  Not in the total: {', '.join(unpriced)}")
    lines.append("  Excludes data transfer, requests, and anything usage-based.")
    return "\n".join(lines)
