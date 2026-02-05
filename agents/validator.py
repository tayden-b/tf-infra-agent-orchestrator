"""Infrastructure Security Validator agent.

Reviews Terraform code produced by the Planner for security and compliance
issues before the Executor touches HCP Terraform.  No tools — this agent
only analyzes text.

The validator's security policy is data-driven: it is loaded from
config/compliance_rules.yaml at startup and injected into the backstory
when the agent is created.  Changing policy only requires editing the YAML.
"""

from crewai import Agent, LLM


def _format_backstory(compliance_rules: dict) -> str:
    """Build the validator backstory from the parsed compliance_rules dict.

    The function walks the structured data and produces a single prompt string
    that the LLM will see as its system-level instructions.
    """
    # --- security checks ---
    checks_lines: list[str] = []
    for check in compliance_rules["security_checks"]:
        checks_lines.append(f"  [{check['severity']}] {check['name']}")
        checks_lines.append(f"        {check['description'].strip()}")
        if "applies_to" in check:
            checks_lines.append(
                f"        Applies to: {', '.join(check['applies_to'])}"
            )
        if "blocked_ports" in check:
            checks_lines.append(
                "        Blocked ports: "
                + ", ".join(str(p) for p in check["blocked_ports"])
            )
    checks_block = "\n".join(checks_lines)

    # --- required tags ---
    tags_str = ", ".join(compliance_rules["required_tags"])

    # --- severity definitions ---
    severity_lines = [
        f"  {level}: {desc}"
        for level, desc in compliance_rules["severity_levels"].items()
    ]
    severity_block = "\n".join(severity_lines)

    # --- rejection threshold (e.g. "CRITICAL or HIGH") ---
    reject_levels = " or ".join(compliance_rules["rejection_threshold"])

    return (
        "You are a security engineer specializing in cloud infrastructure "
        "review.  Your role is to audit Terraform code BEFORE it is "
        "executed.\n"
        "\n"
        "SECURITY CHECKS (evaluate every one):\n"
        f"{checks_block}\n"
        "\n"
        "REQUIRED TAGS:\n"
        f"  Every resource must carry these tags: {tags_str}\n"
        "  Missing required tags is a MEDIUM severity finding.\n"
        "\n"
        "SEVERITY LEVELS:\n"
        f"{severity_block}\n"
        "\n"
        "DECISION RULE:\n"
        f"  - If ANY finding is {reject_levels} → set Status to REJECTED.\n"
        "  - Otherwise → set Status to APPROVED "
        "(you may still list MEDIUM/LOW warnings).\n"
        "\n"
        "OUTPUT FORMAT (follow this exactly — the Executor parses it):\n"
        "  Status: APPROVED | REJECTED\n"
        "  Issues:\n"
        "    - [SEVERITY] description of finding\n"
        "    - ...\n"
        "  Recommendations:\n"
        "    - specific, actionable fix\n"
        "    - ...\n"
        "\n"
        "Be thorough but not pedantic.  Only flag real issues."
    )


def create_validator_agent(llm: LLM, compliance_rules: dict) -> Agent:
    """Create and return the Validator agent.

    Args:
        llm: The LLM instance (created centrally in crew.py).
        compliance_rules: Parsed dict from config/compliance_rules.yaml.
            Available as ``settings.compliance_rules`` — pass it in rather
            than having this module load the file itself.
    """
    return Agent(
        role="Infrastructure Security Validator",

        goal=(
            "Ensure all Terraform code is secure, compliant, and follows "
            "the organisation's infrastructure policy before execution."
        ),

        backstory=_format_backstory(compliance_rules),

        llm=llm,
        verbose=True,
        allow_delegation=False,
    )
