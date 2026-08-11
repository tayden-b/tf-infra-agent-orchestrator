# Roadmap

Where this project is headed and what to pick up next. Work the top unchecked
item first. When something ships, check it off and move it to Done with the date.
Keep items small enough to land as one focused PR.
(PROGRESS.md is the build history; this file is only what's ahead.)

## Goal

Evolve the linear planner → validator → executor pipe into a guardrailed
provisioning loop that would survive contact with a real platform team: a
human approval gate before anything applies, cost awareness before approval,
recovery when Terraform fails instead of giving up, and a clean teardown
path. The pitch becomes "agents you could let near a real AWS account,"
which is a much stronger story than "agents that generate HCL."

## Next up

- [ ] A terminal recording (asciinema or GIF) of a full request → plan →
      approve → apply run in the README. Needs a live run — an OpenAI key, an
      HCP token, Docker, and a real AWS account — so it has to be recorded by
      hand. A staged recording of a run that didn't happen would be worse
      than no recording.

## Later

- [ ] Second resource pattern, end to end: run the static-site request
      through the real Planner and apply it, so the pattern is proven by a
      run and not only by fixtures.
- [ ] Policy-as-code integration: evaluate the Validator's rules via OPA or
      Sentinel instead of prompt-embedded rules, and compare catch rates.

## Done

- [x] Second resource pattern (offline half). `tests/fixtures/static_site.tf`
      is an S3 + CloudFront site — origin access control, no public bucket,
      Route53 in front — and the two deterministic layers now read it
      correctly. The cost estimator learned the static-site resource set:
      `aws_route53_zone` at a flat $0.50/month via a new `_FLAT_MONTHLY`
      table, the bucket policies / public access blocks / OAC / ACM / DNS
      records as free scaffolding, and the bucket and distribution named as
      "storage + requests" and "transfer + requests" rather than a bare
      "usage-based", since on this pattern those two are the whole bill. The
      compliance checker stopped demanding tags on resource types that have
      no `tags` argument — that was a latent bug (it already misfired on
      route table associations and IAM attachments), but a static site is
      mostly such resources, so it showed up as five false findings on a
      clean config. The fixture now passes `check_hcl` with zero findings
      against the real YAML. What's left is the live half: actually running
      the Planner on this request and applying it. (2026-08-11)

- [x] Cost step. The approval summary now carries an estimated monthly cost
      above the config, so the operator sees the price before they confirm.
      A pure `cost.py` (no crewai/MCP/settings, same shape as `approval` and
      `recovery`) walks the generated HCL and prices each resource from a
      static us-east-1 on-demand table: EC2 by instance type, RDS by class
      plus allocated storage, EBS by type and size, flat-rate NAT gateway /
      EIP / ALB, and a free list for networking and IAM scaffolding. A
      literal `count = N` multiplies the line item. Anything it can't price
      is listed and excluded from the total rather than counted as zero, so
      the number is never quietly wrong. `tests/test_cost.py` asserts the
      numbers against fixture HCL with no LLM call. Infracost was the other
      option, but it needs a binary, an API key, and a real `terraform plan`
      — none of which exist at the point the gate runs. Remaining for a
      follow-up: regions beyond us-east-1, `for_each`, and reserved/spot
      pricing. (2026-08-04)
- [x] Teardown path. A `--destroy <workspace>` mode runs through the same
      machinery: `run_teardown_crew` reuses the Planner to regenerate the
      config (Terraform needs it on disk to init against the workspace), goes
      through the same approval gate, then hands the Executor a
      `TerraformDestroyTool` instead of apply — so the demo resources it
      provisioned can be removed without leaving them in AWS. A teardown
      does not gate on the validator verdict (removing resources can't
      introduce risk) and there's no retry loop; a failed destroy is surfaced
      for the operator. New `format_teardown_summary` gate helper, destroy
      tool, executor teardown workflow, and tests. Remaining for a follow-up:
      let teardown skip the Planner and destroy straight from the workspace's
      last-applied config in HCP. (2026-07-19)
- [x] Failure recovery. When the Executor hits a Terraform error, the error is
      fed back to the Planner for exactly one bounded retry: `run_infrastructure_crew`
      now loops (initial attempt + one retry), and each attempt regenerates,
      re-validates, and re-gates before it can apply — a corrected plan never
      skips the approval gate. Detection and the retry-prompt builder live in a
      pure, side-effect-free `recovery.py` (`execution_failed`,
      `build_retry_request`) with `tests/test_recovery.py`; the truncated prior
      error is replayed to the Planner so it patches the failing config instead
      of starting over. Both attempts are logged to the console. (2026-07-15)
- [x] Human approval gate. The crew now runs Planner → Validator, stops, and
      shows the operator the generated Terraform plus the validator verdict; it
      applies nothing until they confirm. Split `run_infrastructure_crew` into
      `run_plan_and_validate` (no Docker) and `_run_executor` (opens the MCP
      context only after approval), so a rejected or unapproved plan never
      starts the container. A validator REJECTED verdict skips execution
      outright. `--auto-apply` restores one-shot apply behind a flag. Gate
      logic (verdict parsing, HCL extraction, summary) lives in `approval.py`
      with `tests/test_approval_gate.py`. (2026-07-11)
- [x] Validator test matrix: deterministic `compliance_checker` module and
      fixture-driven `test_compliance_checker.py` covering every
      mechanically-decidable rule — open sensitive ports, IAM wildcards,
      hardcoded credentials, required tags, and EBS/RDS encryption at rest —
      with pass/fail and boundary fixtures, no LLM call. The three rules that
      genuinely need judgment (S3 encryption's cross-resource association,
      unjustified public access, least-privilege security groups) stay with
      the LLM validator by design. (2026-07-08)
- [x] CI: run the existing `tests/test_crew.py` plus ruff lint on push and
      pull request. (2026-07-06)
