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

- [ ] Validator test matrix: fixture HCL snippets that should pass/fail each
      rule in `config/compliance_rules.yaml`, asserted in unit tests without
      any LLM call. **In progress** — the LLM-free `agents/compliance_checker.py`
      plus `tests/test_compliance_checker.py` now cover the three text-decidable
      rules (open sensitive ports, IAM wildcards, hardcoded credentials).
      Remaining: required-tags and encryption-at-rest need per-resource
      parsing; "unjustified public access" and "least-privilege security
      groups" stay LLM-only by design (they need judgment a static check
      can't give).
- [ ] Human approval gate: an `--approve` flow where the crew stops after
      validation, prints the plan summary, and waits for explicit yes before
      the Executor runs. Auto-apply stays behind a flag, not the default.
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

- [x] Validator test matrix (first slice): deterministic `compliance_checker`
      module and fixture-driven `test_compliance_checker.py` covering open
      sensitive ports, IAM wildcards, and hardcoded credentials — pass/fail
      cases plus the private-CIDR and port-range boundary cases, no LLM call.
      (2026-07-08)
- [x] CI: run the existing `tests/test_crew.py` plus ruff lint on push and
      pull request. (2026-07-06)
