"""CrewAI workflow definition.

Assembles the three agents (Planner → Validator → Executor) into a
sequential crew and runs them.

The MCPServerAdapter context manager owns the connection to the
hashicorp/terraform-mcp-server Docker container.  Everything that touches
the Executor (agent creation, task definition, crew.kickoff) happens inside
that context so the MCP tools stay alive for the duration of the run.
"""

import os

from crewai import Crew, LLM, Process, Task
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters
from rich.console import Console

from agents.executor import create_executor_agent
from agents.planner import create_planner_agent
from agents.terraform_cli_tool import TerraformApplyTool, TerraformInitAndPlanTool
from agents.validator import create_validator_agent
from config.settings import settings

console = Console()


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


def run_infrastructure_crew(user_request: str, organization: str) -> str:
    """Run the full Planner → Validator → Executor pipeline.

    Args:
        user_request: Natural-language infrastructure request from the user.
        organization: HCP Terraform organisation name.

    Returns:
        The final crew output as a string.

    Raises:
        ConnectionError: MCP server failed to start (Docker / token issue).
        ValueError: Bad configuration.
        Exception: Anything else is re-raised after logging.
    """
    # ------------------------------------------------------------------
    # 1. LLM — one instance, shared across all three agents
    # ------------------------------------------------------------------
    llm = LLM(model="openai/gpt-4o-mini", temperature=0.1)

    # ------------------------------------------------------------------
    # 2. Agents that don't need MCP tools (safe to create first)
    # ------------------------------------------------------------------
    planner = create_planner_agent(llm)
    validator = create_validator_agent(llm, settings.compliance_rules)

    # ------------------------------------------------------------------
    # 3. Docker-based MCP server params
    #    Only TFE_TOKEN and TFE_ADDRESS are needed — verified against the
    #    official hashicorp/terraform-mcp-server source.
    # ------------------------------------------------------------------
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

    # ------------------------------------------------------------------
    # 4. Connect to MCP, create Executor, define tasks, run crew
    #    Everything here stays inside the context manager so the Docker
    #    container (and its MCP tools) remains alive until kickoff finishes.
    # ------------------------------------------------------------------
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

        # CLI tools handle the actual terraform lifecycle (init → plan → apply).
        cli_tools = [TerraformInitAndPlanTool(), TerraformApplyTool()]

        all_tools = mcp_executor_tools + cli_tools
        console.print(
            f"[dim]Using {len(mcp_executor_tools)} MCP + "
            f"{len(cli_tools)} CLI tools[/dim]"
        )

        # Executor is the only agent with tools; must be created here.
        executor = create_executor_agent(llm, all_tools)

        # --- tasks (sequential: each consumes the previous via context) ---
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

        task_execute = Task(
            description=(
                "Execute the Terraform configuration IF the validator "
                "approved it.\n\n"
                f"Organisation: {organization}\n\n"
                "If REJECTED: explain why and stop.\n"
                "If APPROVED: follow your workflow to create/find a "
                "workspace and trigger a run.\n"
                "Report results using your output format."
            ),
            expected_output=(
                "Execution report: workspace name, run ID, status, "
                "summary, and next steps."
            ),
            agent=executor,
            context=[task_validate],
        )

        # --- assemble and run ---
        crew = Crew(
            agents=[planner, validator, executor],
            tasks=[task_plan, task_validate, task_execute],
            process=Process.sequential,
            verbose=True,
        )

        result = crew.kickoff()

    # Context manager exit — Docker container stops, connection cleaned up.
    return str(result)
