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

- [ ] Failure recovery: when the Executor hits a Terraform error, feed the
      error back to the Planner for one bounded retry instead of dying.
      Log both attempts.
- [ ] Teardown task: a destroy path through the same pipeline so demo
      resources never linger in AWS.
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
