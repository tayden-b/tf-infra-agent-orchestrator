"""Pure helpers for the human approval gate.

No crewai / MCP / settings imports on purpose: the gate has to decide whether
to stop for approval before anything touches Docker or an LLM, and keeping
this logic side-effect-free means it can be unit-tested on its own. ``cost``
is pure for the same reason, so importing it here keeps that property.
"""

from cost import format_cost_estimate


def parse_validation_status(validation_report: str) -> str:
    """Read the validator's verdict as APPROVED, REJECTED, or UNKNOWN.

    REJECTED wins over APPROVED when both words appear, so an "APPROVED"
    sitting above a later rejection can't wave a bad plan through. UNKNOWN
    means the report never stated a verdict — treated as not-approved upstream.
    """
    text = (validation_report or "").upper()
    if "REJECTED" in text:
        return "REJECTED"
    if "APPROVED" in text:
        return "APPROVED"
    return "UNKNOWN"


def extract_hcl(plan_output: str) -> str:
    """Pull the ```hcl block from the planner output; fall back to raw text.

    The planner is prompted to wrap its config in a single ```hcl fence. If the
    fence is missing we return the whole thing rather than nothing, so the
    approval summary still shows the operator something to judge.
    """
    if not plan_output:
        return ""
    fence = "```hcl"
    start = plan_output.find(fence)
    if start == -1:
        return plan_output.strip()
    start += len(fence)
    end = plan_output.find("```", start)
    if end == -1:
        return plan_output[start:].strip()
    return plan_output[start:end].strip()


def format_plan_summary(plan_output: str, validation_report: str) -> str:
    """Build the plain-text summary an operator reviews before approving.

    Carries the cost estimate alongside the verdict so approval is informed by
    what the config will cost, not just whether it is compliant. Returns a
    string (not a Rich panel) so it stays testable; main.py wraps it for
    display.
    """
    status = parse_validation_status(validation_report)
    hcl = extract_hcl(plan_output)
    report = (validation_report or "").strip() or "(validator produced no report)"
    cost = format_cost_estimate(hcl)
    hcl = hcl or "(planner produced no HCL)"
    return (
        f"Validation status: {status}\n\n"
        f"{cost}\n\n"
        "Terraform to be applied:\n"
        f"{hcl}\n\n"
        "Validator report:\n"
        f"{report}"
    )


def format_teardown_summary(plan_output: str, workspace: str) -> str:
    """Build the plain-text summary an operator reviews before a teardown.

    A teardown regenerates the same config only so Terraform can init against
    the workspace; there is no validator verdict to gate on (removing
    resources can't introduce risk). The summary names the workspace whose
    state will be destroyed and echoes the config, so the operator confirms
    they are tearing down the right thing.
    """
    hcl = extract_hcl(plan_output) or "(planner produced no HCL)"
    workspace = (workspace or "").strip() or "(no workspace named)"
    return (
        "TEARDOWN — this destroys the resources in the workspace state.\n\n"
        f"Workspace: {workspace}\n\n"
        "Config Terraform will destroy:\n"
        f"{hcl}"
    )
