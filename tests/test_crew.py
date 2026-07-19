"""Structural tests for agents and configuration.

These tests verify agents are correctly wired WITHOUT making any LLM API
calls.  A CrewAI LLM instance is created with a dummy key — that key is
never used because no agent is actually executed here.

Run:
    cd <project-root>
    source venv/bin/activate
    pytest tests/
"""

import os

import pytest

# ---------------------------------------------------------------------------
# Env vars must be set BEFORE any config import — Settings validates eagerly
# on first import and will raise if these are missing.
# ---------------------------------------------------------------------------
os.environ.setdefault("OPENAI_API_KEY", "sk-test-placeholder")
os.environ.setdefault("TFE_TOKEN", "test-token-placeholder")
os.environ.setdefault("HCP_ORG", "test-org-placeholder")

from crewai import LLM  # noqa: E402

from agents.planner import create_planner_agent  # noqa: E402
from agents.validator import create_validator_agent  # noqa: E402
from agents.executor import create_executor_agent  # noqa: E402
from config.settings import Settings  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def llm():
    """CrewAI LLM wrapper with a dummy key — never called, so no API hit."""
    return LLM(model="openai/gpt-4o-mini", temperature=0.1)


@pytest.fixture
def compliance_rules():
    """Minimal rules dict matching the shape of compliance_rules.yaml.

    Used for unit tests that don't need the full YAML — keeps tests fast and
    independent of the file on disk.
    """
    return {
        "required_tags": ["Environment", "ManagedBy", "Purpose"],
        "security_checks": [
            {
                "name": "No hardcoded credentials",
                "severity": "CRITICAL",
                "description": "Secrets must not appear in code.\n",
            },
            {
                "name": "Encryption at rest",
                "severity": "HIGH",
                "applies_to": ["S3", "RDS"],
                "description": "Data at rest must be encrypted.\n",
            },
            {
                "name": "No open sensitive ports",
                "severity": "CRITICAL",
                "blocked_ports": [22, 3389],
                "description": "No 0.0.0.0/0 on SSH or RDP.\n",
            },
        ],
        "severity_levels": {
            "CRITICAL": "Security vulnerabilities",
            "HIGH": "Compliance violations",
            "MEDIUM": "Best-practice violations",
            "LOW": "Style issues",
        },
        "rejection_threshold": ["CRITICAL", "HIGH"],
    }


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
class TestSettings:
    def test_raises_on_missing_required_var(self, monkeypatch):
        """Settings must raise ValueError when a required var is absent."""
        monkeypatch.delenv("TFE_TOKEN", raising=False)
        with pytest.raises(ValueError, match="TFE_TOKEN"):
            Settings()

    def test_loads_successfully_with_all_vars_present(self):
        """Settings should initialise cleanly when env vars are set."""
        s = Settings()
        assert s.hcp_org == os.environ["HCP_ORG"]
        assert s.tfe_address == "https://app.terraform.io"  # default
        assert "security_checks" in s.compliance_rules

    def test_compliance_rules_have_required_keys(self):
        """The loaded YAML must contain the four keys settings.py checks for."""
        s = Settings()
        for key in ("required_tags", "security_checks", "severity_levels", "rejection_threshold"):
            assert key in s.compliance_rules, f"compliance_rules missing: {key}"


# ---------------------------------------------------------------------------
# Planner agent
# ---------------------------------------------------------------------------
class TestPlannerAgent:
    def test_creates_successfully(self, llm):
        agent = create_planner_agent(llm)
        assert agent is not None

    def test_role_identifies_as_planner(self, llm):
        agent = create_planner_agent(llm)
        assert "Planner" in agent.role

    def test_has_no_tools(self, llm):
        """Only the Executor should ever have tools."""
        agent = create_planner_agent(llm)
        assert not agent.tools  # [] or None — both falsy

    def test_delegation_disabled(self, llm):
        agent = create_planner_agent(llm)
        assert agent.allow_delegation is False

    def test_backstory_specifies_hcl_output_block(self, llm):
        """LLM must be told to output ```hcl — executor and tests rely on it."""
        agent = create_planner_agent(llm)
        assert "```hcl" in agent.backstory

    def test_backstory_specifies_managed_by_tag(self, llm):
        """ManagedBy tag value is the project name — must be in backstory."""
        agent = create_planner_agent(llm)
        assert "tf-infra-agent-orchestrator" in agent.backstory


# ---------------------------------------------------------------------------
# Validator agent — unit tests (mock rules)
# ---------------------------------------------------------------------------
class TestValidatorAgent:
    def test_creates_successfully(self, llm, compliance_rules):
        agent = create_validator_agent(llm, compliance_rules)
        assert agent is not None

    def test_role_identifies_as_validator(self, llm, compliance_rules):
        agent = create_validator_agent(llm, compliance_rules)
        assert "Validator" in agent.role

    def test_has_no_tools(self, llm, compliance_rules):
        """Only the Executor should ever have tools."""
        agent = create_validator_agent(llm, compliance_rules)
        assert not agent.tools

    def test_delegation_disabled(self, llm, compliance_rules):
        agent = create_validator_agent(llm, compliance_rules)
        assert agent.allow_delegation is False

    def test_backstory_contains_all_check_names(self, llm, compliance_rules):
        """Every check name from the rules dict must appear in the backstory."""
        agent = create_validator_agent(llm, compliance_rules)
        for check in compliance_rules["security_checks"]:
            assert check["name"] in agent.backstory

    def test_backstory_contains_required_tags(self, llm, compliance_rules):
        agent = create_validator_agent(llm, compliance_rules)
        for tag in compliance_rules["required_tags"]:
            assert tag in agent.backstory

    def test_backstory_contains_approved_and_rejected(self, llm, compliance_rules):
        """Output format must include both possible statuses."""
        agent = create_validator_agent(llm, compliance_rules)
        assert "APPROVED" in agent.backstory
        assert "REJECTED" in agent.backstory

    def test_backstory_renders_applies_to_metadata(self, llm, compliance_rules):
        """Optional applies_to list must be rendered for checks that have it."""
        agent = create_validator_agent(llm, compliance_rules)
        assert "S3" in agent.backstory
        assert "RDS" in agent.backstory

    def test_backstory_renders_blocked_ports_metadata(self, llm, compliance_rules):
        """Optional blocked_ports list must be rendered for checks that have it."""
        agent = create_validator_agent(llm, compliance_rules)
        assert "22" in agent.backstory
        assert "3389" in agent.backstory


# ---------------------------------------------------------------------------
# Validator agent — integration test (real YAML from disk)
# ---------------------------------------------------------------------------
class TestValidatorWithRealRules:
    """Smoke-test the validator against the actual compliance_rules.yaml.

    If the YAML structure changes in a way the formatter doesn't handle,
    this test breaks — that's the point.
    """

    def test_creates_with_real_rules(self, llm):
        rules = Settings().compliance_rules
        agent = create_validator_agent(llm, rules)
        assert agent is not None

    def test_real_backstory_contains_all_six_checks(self, llm):
        rules = Settings().compliance_rules
        agent = create_validator_agent(llm, rules)
        expected_names = [c["name"] for c in rules["security_checks"]]
        for name in expected_names:
            assert name in agent.backstory, f"missing check: {name}"

    def test_real_backstory_contains_blocked_ports(self, llm):
        """The real YAML blocks ports 22, 3389, 3306, 5432."""
        rules = Settings().compliance_rules
        agent = create_validator_agent(llm, rules)
        for port in (22, 3389, 3306, 5432):
            assert str(port) in agent.backstory


# ---------------------------------------------------------------------------
# Executor agent
# ---------------------------------------------------------------------------
class TestExecutorAgent:
    """Structural tests for the Executor.

    Real MCP / CLI tools cannot be created in unit tests.  We pass an empty
    list — CrewAI accepts it.  The assertions that matter are on the backstory:
    every tool name, every safety rule, and the hybrid-workflow guidance must
    be present because that's what the LLM will actually see at runtime.
    """

    def test_creates_successfully(self, llm):
        agent = create_executor_agent(llm, tools=[])
        assert agent is not None

    def test_role_identifies_as_executor(self, llm):
        agent = create_executor_agent(llm, tools=[])
        assert "Executor" in agent.role

    def test_delegation_disabled(self, llm):
        agent = create_executor_agent(llm, tools=[])
        assert agent.allow_delegation is False

    # --- backstory: all tool names (MCP + CLI) ------------------------------
    def test_backstory_contains_all_tool_names(self, llm):
        """Every tool the executor might call must be documented in backstory."""
        agent = create_executor_agent(llm, tools=[])
        expected_tools = [
            # MCP tools
            "list_workspaces",
            "create_workspace",
            "get_workspace_details",
            "list_variable_sets",
            "attach_variable_set_to_workspaces",
            "get_run_details",
            # CLI tools
            "terraform_init_and_plan",
            "terraform_apply",
        ]
        for name in expected_tools:
            assert name in agent.backstory, f"missing tool: {name}"

    # --- backstory: safety rules --------------------------------------------
    def test_backstory_contains_rejection_guard(self, llm):
        """Executor must be told to stop if validation was REJECTED."""
        agent = create_executor_agent(llm, tools=[])
        assert "REJECTED" in agent.backstory

    def test_backstory_forbids_destroy_without_explicit_request(self, llm):
        """Destroy must never happen unless user explicitly asked."""
        agent = create_executor_agent(llm, tools=[])
        assert "Destroy" in agent.backstory
        assert "explicitly" in agent.backstory

    def test_backstory_documents_teardown_workflow(self, llm):
        """Executor must know the destroy tool and the teardown steps."""
        agent = create_executor_agent(llm, tools=[])
        assert "terraform_destroy" in agent.backstory
        assert "TEARDOWN WORKFLOW" in agent.backstory

    # --- backstory: hybrid workflow -----------------------------------------
    def test_backstory_documents_variable_set_workflow(self, llm):
        """Executor must know to find and attach the AWS variable set."""
        agent = create_executor_agent(llm, tools=[])
        assert "variable set" in agent.backstory.lower()
        assert "AWS" in agent.backstory

    def test_backstory_documents_backend_cloud_injection(self, llm):
        """Executor must know the CLI tool adds the backend block."""
        agent = create_executor_agent(llm, tools=[])
        assert "backend" in agent.backstory


# ---------------------------------------------------------------------------
# Terraform CLI tools (unit tests — no Docker / API)
# ---------------------------------------------------------------------------
class TestTerraformCLITools:
    """Structural and behaviour tests for the custom CLI tools."""

    def test_init_and_plan_tool_instantiates(self):
        from agents.terraform_cli_tool import TerraformInitAndPlanTool

        tool = TerraformInitAndPlanTool()
        assert tool is not None

    def test_init_and_plan_tool_has_correct_name(self):
        from agents.terraform_cli_tool import TerraformInitAndPlanTool

        tool = TerraformInitAndPlanTool()
        assert tool.name == "terraform_init_and_plan"

    def test_init_and_plan_tool_args_schema_has_required_fields(self):
        from agents.terraform_cli_tool import TerraformInitAndPlanTool

        tool = TerraformInitAndPlanTool()
        fields = tool.args_schema.model_fields
        assert "hcl_content" in fields
        assert "workspace_name" in fields
        assert "org_name" in fields

    def test_apply_tool_instantiates(self):
        from agents.terraform_cli_tool import TerraformApplyTool

        tool = TerraformApplyTool()
        assert tool is not None

    def test_apply_tool_has_correct_name(self):
        from agents.terraform_cli_tool import TerraformApplyTool

        tool = TerraformApplyTool()
        assert tool.name == "terraform_apply"

    def test_apply_tool_rejects_without_confirmation(self):
        from agents.terraform_cli_tool import TerraformApplyTool

        tool = TerraformApplyTool()
        result = tool._run(confirm="no")
        assert "cancelled" in result.lower()

    def test_destroy_tool_has_correct_name(self):
        from agents.terraform_cli_tool import TerraformDestroyTool

        tool = TerraformDestroyTool()
        assert tool.name == "terraform_destroy"

    def test_destroy_tool_rejects_without_confirmation(self):
        from agents.terraform_cli_tool import TerraformDestroyTool

        tool = TerraformDestroyTool()
        result = tool._run(confirm="no")
        assert "cancelled" in result.lower()
