"""Fixture tests for the cost estimator.

Imports only ``cost`` — no crewai, MCP, settings, or network — so the numbers
are asserted against HCL text with nothing installed and no API key.
"""

from pathlib import Path

import pytest

from cost import HOURS_PER_MONTH, estimate, format_cost_estimate, total

STATIC_SITE = (Path(__file__).parent / "fixtures" / "static_site.tf").read_text()

EC2 = '''
resource "aws_instance" "web" {
  instance_type = "t3.micro"
  tags = { Environment = "dev" }
}
'''

FREE_ONLY = '''
resource "aws_vpc" "main" { cidr_block = "10.0.0.0/16" }
resource "aws_subnet" "a" { vpc_id = aws_vpc.main.id }
'''


class TestEstimate:
    def test_prices_a_known_instance_type(self):
        items = estimate(EC2)
        assert len(items) == 1
        assert items[0].address == "aws_instance.web"
        assert items[0].monthly_usd == 0.0104 * HOURS_PER_MONTH

    def test_unknown_instance_type_is_unpriced_not_zero(self):
        items = estimate('resource "aws_instance" "big" { instance_type = "x9.mega" }')
        assert items[0].monthly_usd is None
        assert items[0].detail == "x9.mega"

    def test_count_multiplies_the_line_item(self):
        items = estimate(
            'resource "aws_instance" "web" {\n'
            '  count = 3\n'
            '  instance_type = "t3.micro"\n'
            "}"
        )
        assert items[0].monthly_usd == 3 * 0.0104 * HOURS_PER_MONTH
        assert "x3" in items[0].detail

    def test_networking_scaffolding_is_free(self):
        assert [i.monthly_usd for i in estimate(FREE_ONLY)] == [0.0, 0.0]

    def test_nat_gateway_is_flat_hourly(self):
        items = estimate('resource "aws_nat_gateway" "main" { subnet_id = "s" }')
        assert items[0].monthly_usd == 0.045 * HOURS_PER_MONTH

    def test_ebs_volume_priced_by_size_and_type(self):
        items = estimate(
            'resource "aws_ebs_volume" "data" {\n'
            '  volume_type = "gp3"\n'
            "  size = 100\n"
            "}"
        )
        assert items[0].monthly_usd == 8.0

    def test_rds_adds_storage_to_the_instance_rate(self):
        items = estimate(
            'resource "aws_db_instance" "db" {\n'
            '  instance_class = "db.t3.micro"\n'
            "  allocated_storage = 20\n"
            "}"
        )
        assert items[0].monthly_usd == 0.017 * HOURS_PER_MONTH + 20 * 0.115

    def test_unrecognised_resource_is_usage_based(self):
        items = estimate('resource "aws_mq_broker" "q" { broker_name = "b" }')
        assert items[0].detail == "usage-based"
        assert items[0].monthly_usd is None

    def test_nested_blocks_stay_with_their_parent(self):
        hcl = (
            'resource "aws_instance" "web" {\n'
            '  instance_type = "t3.small"\n'
            "  root_block_device { volume_size = 8 }\n"
            "}\n"
            'resource "aws_vpc" "main" { cidr_block = "10.0.0.0/16" }'
        )
        assert [i.address for i in estimate(hcl)] == [
            "aws_instance.web",
            "aws_vpc.main",
        ]

    def test_empty_config_has_no_items(self):
        assert estimate("") == []


class TestStaticSitePattern:
    """The second resource pattern: S3 + CloudFront instead of EC2 + VPC."""

    def test_hosted_zone_is_flat_monthly(self):
        items = estimate('resource "aws_route53_zone" "z" { name = "example.com" }')
        assert items[0].monthly_usd == 0.50

    @pytest.mark.parametrize(
        "rtype",
        [
            "aws_s3_bucket_policy",
            "aws_s3_bucket_public_access_block",
            "aws_cloudfront_origin_access_control",
            "aws_acm_certificate",
            "aws_route53_record",
        ],
    )
    def test_static_site_scaffolding_is_free(self, rtype):
        assert estimate(f'resource "{rtype}" "r" {{}}')[0].monthly_usd == 0.0

    def test_bucket_and_distribution_name_the_usage_that_bills(self):
        items = {i.address: i for i in estimate(STATIC_SITE)}
        bucket = items["aws_s3_bucket.site"]
        cdn = items["aws_cloudfront_distribution.site"]
        assert bucket.monthly_usd is None
        assert cdn.monthly_usd is None
        assert "storage" in bucket.detail
        assert "transfer" in cdn.detail

    def test_only_the_hosted_zone_lands_in_the_total(self):
        assert total(estimate(STATIC_SITE)) == 0.50

    def test_summary_names_the_two_it_could_not_price(self):
        out = format_cost_estimate(STATIC_SITE)
        assert "Not in the total: aws_s3_bucket.site, aws_cloudfront_distribution.site" in out


class TestTotal:
    def test_excludes_unpriced_rather_than_zeroing_them(self):
        hcl = EC2 + '\nresource "aws_s3_bucket" "assets" { bucket = "b" }'
        assert total(estimate(hcl)) == 0.0104 * HOURS_PER_MONTH


class TestFormatCostEstimate:
    def test_lists_items_and_a_total(self):
        out = format_cost_estimate(EC2)
        assert "aws_instance.web (t3.micro)" in out
        assert "$7.59" in out
        assert "Total of priced items" in out

    def test_names_what_it_could_not_price(self):
        out = format_cost_estimate('resource "aws_s3_bucket" "assets" { bucket = "b" }')
        assert "not priced" in out
        assert "Not in the total: aws_s3_bucket.assets" in out

    def test_says_so_when_there_is_nothing_to_price(self):
        assert "no resources found" in format_cost_estimate("")
