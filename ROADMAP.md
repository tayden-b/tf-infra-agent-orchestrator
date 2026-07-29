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

- [ ] Cost step: parse the plan (or use Infracost if it stays simple) and
      surface estimated monthly cost in the validation summary, so approval
      is informed.

## Later

- [ ] A terminal recording (asciinema or GIF) of a full request → plan →
      approve → apply run in the README.
- [ ] Second resource pattern beyond EC2/VPC (e.g. S3 + CloudFront static
      site) to prove the planner generalizes.
- [ ] Policy-as-code integration: evaluate the Validator's rules via OPA or
      Sentinel instead of prompt-embedded rules, and compare catch rates.

## Done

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
