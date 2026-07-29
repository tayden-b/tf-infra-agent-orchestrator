"""CrewAI workflow definition.

Assembles the three agents (Planner → Validator → Executor) into a
sequential crew and runs them.

The MCPServerAdapter context manager owns the connection to the
hashicorp/terraform-mcp-server Docker container.  Everything that touches
the Executor (agent creation, task definition, crew.kickoff) happens inside
that context so the MCP tools stay alive for the duration of the run.
"""

import os
from typing import Callable, Optional

from crewai import Crew, LLM, Process, Task
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters
from rich.console import Console

from agents.executor import create_executor_agent
from agents.planner import create_planner_agent
from agents.terraform_cli_tool import (
    TerraformApplyTool,
    TerraformDestroyTool,
    TerraformInitAndPlanTool,
)
from agents.validator import create_validator_agent
from approval import (
    format_plan_summary,
    format_teardown_summary,
    parse_validation_status,
)
from config.settings import settings
from recovery import build_retry_request, execution_failed

console = Console()

# One initial execution plus at most one recovery retry.
_MAX_EXECUTION_ATTEMPTS = 2


# ----------------------------------------------------------------------
# mcpadapt schema sanitiser
# ----------------------------------------------------------------------
# The hashicorp/terraform-mcp-server exposes tools whose parameter
# schemas contain artifacts that OpenAI's strict validation rejects:
#   anyOf: []   enum: null   items: null   properties: {}   title: ""
# _clean_schema strips all of those recursively.  _ensure_property_types
# adds a "type" field to any property that's missing one (mcpadapt omits
# it for optional params).  _patch_tool_schemas applies both transforms
# by monkey-patching model_json_schema on each tool's args_schema class.
# ----------------------------------------------------------------------
def _clean_schema(obj):
    """Recursively strip null/empty artifacts from a JSON-schema dict."""
    if not isinstance(obj, dict):
        return obj
    out = {}
    for k, v in obj.items():
        if v is None:
            continue                          # enum: null, items: null, default: null
        if k == "anyOf" and v == []:
            continue                          # anyOf: []
        if k == "title" and v == "":
            continue                          # title: ""
        if k == "properties" and v == {}:
            continue                          # properties: {} on leaf fields
        if isinstance(v, dict):
            out[k] = _clean_schema(v)
        elif isinstance(v, list):
            out[k] = [_clean_schema(i) if isinstance(i, dict) else i for i in v]
        else:
            out[k] = v
    return out


def _ensure_property_types(schema):
    """Add 'type' where possible; drop properties we can't reliably type.

    mcpadapt loses type info for optional params (they arrive as default:null,
    no type).  After _clean_schema strips the null default, we have no signal
    for the real type — could be string, integer, boolean…  Guessing wrong
    (e.g. typing 'page' as string) causes the MCP server to reject the call
    AND makes the LLM fill in empty-string placeholders for every optional
    field, leading to retry loops.  The safe fix: remove any property that is
    optional (not in required), has no default, and has no type.  Required
    params and params with real defaults are always correctly typed.
    """
    required = set(schema.get("required", []))
    props = schema.get("properties", {})
    drop = []
    for name, prop in props.items():
        if "type" in prop:
            continue                          # already typed — keep
        if "enum" in prop:
            prop["type"] = "string"           # TF MCP enums are all strings
        elif "default" in prop:
            prop["type"] = "boolean" if isinstance(prop["default"], bool) else "string"
        elif name in required:
            prop["type"] = "string"           # required but untyped — must keep
        else:
            drop.append(name)                 # optional + untyped — remove
    for name in drop:
        del props[name]
    return schema


def _patch_tool_schemas(tools):
    """Fix args_schema on each tool so OpenAI accepts the function defs."""
    for tool in tools:
        cls = tool.args_schema
        cleaned = _ensure_property_types(_clean_schema(cls.model_json_schema()))
        # Default-arg trick (_s=cleaned) captures the value per iteration.
        cls.model_json_schema = classmethod(lambda c, _s=cleaned, **kw: _s)


def run_plan_and_validate(
    user_request: str, organization: str, llm: LLM
) -> tuple[str, str]:
    """Run just the Planner → Validator pair and return their raw outputs.

    Neither agent needs MCP tools, so this stays outside the Docker context —
    we only spin up the MCP server later, and only if the plan is approved.

    Returns:
        A (plan_hcl, validation_report) tuple of the two agents' raw text.
    """
    planner = create_planner_agent(llm)
    validator = create_validator_agent(llm, settings.compliance_rules)

    task_plan = Task(
        description=(
            "Generate Terraform code for the following request.\n\n"
            f"REQUEST: {user_request}\n\n"
            "CONTEXT:\n"
            "- Target cloud: AWS\n"
            f"- HCP Terraform Organisation: {organization}\n\n"
            "Generate a complete, valid Terraform HCL configuration."
        ),
        expected_output="Complete Terraform HCL code in a ```hcl block.",
        agent=planner,
    )

    task_validate = Task(
        description=(
            "Review the Terraform code produced by the Planner for "
            "security and compliance issues.\n\n"
            "Provide your full assessment using the output format in "
            "your instructions."
        ),
        expected_output=(
            "Validation report: Status (APPROVED or REJECTED), "
            "Issues list with severities, and Recommendations."
        ),
        agent=validator,
        context=[task_plan],
    )

    crew = Crew(
        agents=[planner, validator],
        tasks=[task_plan, task_validate],
        process=Process.sequential,
        verbose=True,
    )
    crew.kickoff()

    plan_hcl = task_plan.output.raw if task_plan.output else ""
    validation_report = task_validate.output.raw if task_validate.output else ""
    return plan_hcl, validation_report


def _run_executor(
    user_request: str,
    organization: str,
    plan_hcl: str,
    validation_report: str,
    llm: LLM,
    destroy: bool = False,
) -> str:
    """Provision (or tear down) the approved plan via the Docker/MCP context.

    The plan and validation report are passed in as text (this crew runs
    separately from the plan/validate crew), so they go straight into the
    Executor task description. When ``destroy`` is set, the executor is given
    the destroy tool and told to init against the existing workspace and
    remove its resources instead of applying.
    """
    # Only TFE_TOKEN and TFE_ADDRESS are needed — verified against the
    # official hashicorp/terraform-mcp-server source.
    server_params = StdioServerParameters(
        command="docker",
        args=[
            "run", "-i", "--rm",
            "-e", f"TFE_TOKEN={settings.tfe_token}",
            "-e", f"TFE_ADDRESS={settings.tfe_address}",
            "hashicorp/terraform-mcp-server:latest",
        ],
        env={**os.environ},  # docker CLI itself needs PATH, HOME, etc.
    )

    # Everything here stays inside the context manager so the Docker container
    # (and its MCP tools) remains alive until kickoff finishes.
    console.print("[dim]Connecting to HCP Terraform MCP server...[/dim]")

    with MCPServerAdapter(server_params, connect_timeout=60) as mcp_tools:
        console.print(
            f"[green]Connected — {len(mcp_tools)} tools available[/green]"
        )

        # The MCP server exposes ~39 tools, several of which have null
        # parameter schemas that OpenAI rejects.  Filter to exactly the ones
        # the Executor needs for workspace + variable-set management.
        _NEEDED_MCP_TOOLS = {
            "list_workspaces",
            "create_workspace",
            "get_workspace_details",
            "list_variable_sets",
            "attach_variable_set_to_workspaces",
            "get_run_details",
        }
        mcp_executor_tools = [t for t in mcp_tools if t.name in _NEEDED_MCP_TOOLS]
        _patch_tool_schemas(mcp_executor_tools)   # fix schemas before OpenAI sees them

        # CLI tools handle the actual terraform lifecycle. Teardown swaps the
        # apply tool for destroy so the executor can only remove, never apply.
        cli_tools = [TerraformInitAndPlanTool()]
        cli_tools.append(TerraformDestroyTool() if destroy else TerraformApplyTool())

        all_tools = mcp_executor_tools + cli_tools
        console.print(
            f"[dim]Using {len(mcp_executor_tools)} MCP + "
            f"{len(cli_tools)} CLI tools[/dim]"
        )

        # Executor is the only agent with tools; must be created here.
        executor = create_executor_agent(llm, all_tools)

        if destroy:
            task_description = (
                "A human operator has APPROVED a TEARDOWN. Destroy the "
                "resources this config provisioned — do not apply anything.\n\n"
                f"Organisation: {organization}\n"
                f"Original request: {user_request}\n\n"
                "TERRAFORM CONFIG (matches what is deployed):\n"
                f"{plan_hcl}\n\n"
                "Find the existing workspace for this request, attach the AWS "
                "variable set if needed, run terraform_init_and_plan to point "
                "the directory at that workspace, then call terraform_destroy "
                "with confirm='yes'. Report results using your output format."
            )
        else:
            task_description = (
                "A human operator has APPROVED the plan below. Provision it.\n\n"
                f"Organisation: {organization}\n"
                f"Original request: {user_request}\n\n"
                "TERRAFORM TO APPLY:\n"
                f"{plan_hcl}\n\n"
                "VALIDATOR REPORT:\n"
                f"{validation_report}\n\n"
                "Follow your workflow to create/find a workspace and trigger a "
                "run. Report results using your output format."
            )

        task_execute = Task(
            description=task_description,
            expected_output=(
                "Execution report: workspace name, run ID, status, "
                "summary, and next steps."
            ),
            agent=executor,
        )

        crew = Crew(
            agents=[executor],
            tasks=[task_execute],
            process=Process.sequential,
            verbose=True,
        )

        result = crew.kickoff()

    # Context manager exit — Docker container stops, connection cleaned up.
    return str(result)


def run_infrastructure_crew(
    user_request: str,
    organization: str,
    auto_apply: bool = False,
    approval_callback: Optional[Callable[[str], bool]] = None,
) -> str:
    """Run the Planner → Validator → (gate) → Executor pipeline.

    The plan is generated and validated first. Nothing is applied until either
    the validator approves AND the operator confirms via ``approval_callback``,
    or ``auto_apply`` is set. A REJECTED plan is never executed regardless.

    If the Executor hits a Terraform error, the error is fed back to the
    Planner for exactly one bounded retry: a corrected plan is generated,
    re-validated, re-gated, and executed once more. Both attempts are logged.

    Args:
        user_request: Natural-language infrastructure request from the user.
        organization: HCP Terraform organisation name.
        auto_apply: Skip the approval gate and apply as soon as validation
            passes. Off by default — the gate is the safe path.
        approval_callback: Called with the plan summary; return True to apply.
            Required for an apply when ``auto_apply`` is False.

    Returns:
        The executor's output, or the plan summary plus a note if nothing was
        applied.

    Raises:
        ConnectionError: MCP server failed to start (Docker / token issue).
        ValueError: Bad configuration.
        Exception: Anything else is re-raised after logging.
    """
    llm = LLM(model="openai/gpt-4o-mini", temperature=0.1)

    # Plan request starts as the user's; on a retry it carries the prior error.
    plan_request = user_request
    result = ""

    for attempt in range(1, _MAX_EXECUTION_ATTEMPTS + 1):
        plan_hcl, validation_report = run_plan_and_validate(
            plan_request, organization, llm
        )
        status = parse_validation_status(validation_report)
        summary = format_plan_summary(plan_hcl, validation_report)

        # The gate runs on every attempt — a corrected plan must clear
        # validation and approval again before it is allowed to apply.
        if status == "REJECTED":
            return f"{summary}\n\nExecution skipped: the validator rejected this plan."

        if not auto_apply:
            approved = bool(approval_callback and approval_callback(summary))
            if not approved:
                return f"{summary}\n\nExecution skipped: approval was not granted."

        console.print(
            f"[dim]Execution attempt {attempt} of "
            f"{_MAX_EXECUTION_ATTEMPTS}...[/dim]"
        )
        result = _run_executor(
            user_request, organization, plan_hcl, validation_report, llm
        )

        if not execution_failed(result):
            return result

        console.print(
            f"[yellow]Attempt {attempt} hit a Terraform error.[/yellow]"
        )
        if attempt < _MAX_EXECUTION_ATTEMPTS:
            console.print("[dim]Feeding the error back to the Planner for one retry...[/dim]")
            plan_request = build_retry_request(user_request, plan_hcl, result)

    return (
        f"{result}\n\n"
        f"Execution failed after {_MAX_EXECUTION_ATTEMPTS} attempts "
        "(one bounded retry). The Terraform error persisted — see the attempts "
        "logged above."
    )


def run_teardown_crew(
    user_request: str,
    organization: str,
    workspace: str,
    auto_approve: bool = False,
    approval_callback: Optional[Callable[[str], bool]] = None,
) -> str:
    """Tear down what a request provisioned, so demo resources don't linger.

    Reuses the same Planner to regenerate the config (Terraform needs it on
    disk to init against the workspace), then routes through the same approval
    gate and Executor as a provision — but the Executor gets the destroy tool
    instead of apply. Unlike a provision, the validator verdict does not gate
    a teardown: removing resources can't introduce risk. There is no retry
    loop — a failed destroy is surfaced for the operator to handle.

    ``workspace`` is the workspace to destroy; ``auto_approve`` skips the gate
    (off by default); ``approval_callback`` receives the teardown summary and
    returns True to destroy. Returns the executor's output, or the summary
    plus a note if nothing was destroyed.
    """
    llm = LLM(model="openai/gpt-4o-mini", temperature=0.1)

    plan_hcl, validation_report = run_plan_and_validate(
        user_request, organization, llm
    )
    summary = format_teardown_summary(plan_hcl, workspace)

    if not auto_approve:
        approved = bool(approval_callback and approval_callback(summary))
        if not approved:
            return f"{summary}\n\nTeardown skipped: approval was not granted."

    console.print("[dim]Tearing down — running terraform destroy...[/dim]")
    return _run_executor(
        user_request, organization, plan_hcl, validation_report, llm, destroy=True
    )
