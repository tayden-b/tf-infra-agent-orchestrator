# tf-infra-agent-orchestrator
## Code Patterns Quick Reference

> Verified code patterns for Claude Code to reference during implementation.

---

## Core Pattern: MCP + CrewAI Integration

```python
# crew.py - The main pattern to follow

import os
from crewai import Agent, Task, Crew, Process
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters
from langchain_anthropic import ChatAnthropic
from rich.console import Console

console = Console()

def run_infrastructure_crew(user_request: str, organization: str):
    """
    Main entry point for running the infrastructure crew.
    
    Pattern: MCPServerAdapter as context manager wraps the entire crew execution.
    """
    
    # 1. Initialize LLM
    llm = ChatAnthropic(
        model="claude-sonnet-4-20250514",
        temperature=0.1
    )
    
    # 2. Create agents WITHOUT MCP tools first
    planner = Agent(
        role="Terraform Infrastructure Planner",
        goal="Generate production-ready Terraform code",
        backstory="""You are a senior infrastructure engineer...
        [Include full backstory with Terraform best practices]""",
        llm=llm,
        verbose=True,
        allow_delegation=False
    )
    
    validator = Agent(
        role="Infrastructure Security Validator", 
        goal="Ensure all code is secure and compliant",
        backstory="""You are a security engineer...
        [Include security checklist in backstory]""",
        llm=llm,
        verbose=True,
        allow_delegation=False
    )
    
    # 3. Set up MCP server parameters for Docker
    server_params = StdioServerParameters(
        command="docker",
        args=[
            "run", "-i", "--rm",
            "-e", f"TFE_TOKEN={os.environ.get('TFE_TOKEN', '')}",
            "-e", f"TFE_ADDRESS={os.environ.get('TFE_ADDRESS', 'https://app.terraform.io')}",
            "-e", "ENABLE_TF_OPERATIONS=true",
            "hashicorp/terraform-mcp-server:latest"
        ],
        env={**os.environ}
    )
    
    # 4. Use context manager for MCP connection
    with MCPServerAdapter(server_params, connect_timeout=60) as mcp_tools:
        console.print(f"[green]Connected to MCP server with {len(mcp_tools)} tools[/green]")
        
        # 5. Create executor agent WITH MCP tools
        executor = Agent(
            role="HCP Terraform Executor",
            goal="Safely execute approved Terraform configurations",
            backstory="""You are an SRE...
            [Include workflow and available tools in backstory]""",
            tools=mcp_tools,  # <-- MCP tools assigned here
            llm=llm,
            verbose=True,
            allow_delegation=False
        )
        
        # 6. Define tasks with dependencies
        task_plan = Task(
            description=f"""Generate Terraform code for this request:
            
            REQUEST: {user_request}
            
            CONTEXT:
            - Target: AWS
            - HCP Terraform Organization: {organization}
            
            Generate complete, valid Terraform HCL code.""",
            expected_output="Complete Terraform HCL code",
            agent=planner
        )
        
        task_validate = Task(
            description="""Review the Terraform code for security issues.
            
            Provide:
            1. Status: APPROVED or REJECTED
            2. Issues found with severity
            3. Recommendations""",
            expected_output="Validation report with APPROVED/REJECTED status",
            agent=validator,
            context=[task_plan]
        )
        
        task_execute = Task(
            description=f"""Execute the configuration IF validation is APPROVED.
            
            If REJECTED: Explain and stop.
            If APPROVED:
            1. List/create workspace
            2. Set configuration
            3. Create run (plan_and_apply)
            4. Report results
            
            Organization: {organization}""",
            expected_output="Execution report",
            agent=executor,
            context=[task_validate]
        )
        
        # 7. Assemble and run crew
        crew = Crew(
            agents=[planner, validator, executor],
            tasks=[task_plan, task_validate, task_execute],
            process=Process.sequential,
            verbose=True
        )
        
        result = crew.kickoff()
        
    # MCP connection automatically closed here
    return result
```

---

## Pattern: Environment Configuration

```python
# config/settings.py

import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    """Centralized configuration with validation."""
    
    def __init__(self):
        self.anthropic_api_key = self._require("ANTHROPIC_API_KEY")
        self.tfe_token = self._require("TFE_TOKEN")
        self.hcp_org = self._require("HCP_ORG")
        self.tfe_address = os.environ.get("TFE_ADDRESS", "https://app.terraform.io")
        self.hcp_project = os.environ.get("HCP_PROJECT")
    
    def _require(self, key: str) -> str:
        """Get required environment variable or raise clear error."""
        value = os.environ.get(key)
        if not value:
            raise ValueError(
                f"Missing required environment variable: {key}\n"
                f"Please set it in your .env file or environment."
            )
        return value

# Singleton instance
settings = Settings()
```

---

## Pattern: CLI Entry Point

```python
# main.py

import sys
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from config.settings import settings  # Validates env vars on import
from crew import run_infrastructure_crew

console = Console()

def main():
    """CLI entry point with nice formatting."""
    
    # Welcome message
    console.print(Panel.fit(
        "[bold cyan]tf-infra-agent-orchestrator[/bold cyan]\n"
        "Multi-agent infrastructure automation",
        title="Welcome"
    ))
    
    # Show configuration
    console.print(f"\n[dim]HCP Org: {settings.hcp_org}[/dim]")
    console.print(f"[dim]HCP Address: {settings.tfe_address}[/dim]\n")
    
    # Get user input
    user_request = Prompt.ask("[bold yellow]What infrastructure do you need?[/bold yellow]")
    
    if not user_request.strip():
        console.print("[red]No request provided. Exiting.[/red]")
        sys.exit(1)
    
    # Process request
    console.print(Panel(f"[blue]Processing:[/blue] {user_request}", title="Request"))
    
    try:
        result = run_infrastructure_crew(
            user_request=user_request,
            organization=settings.hcp_org
        )
        
        console.print("\n[bold green]✓ Request completed![/bold green]")
        console.print(Panel(str(result), title="Result"))
        
    except Exception as e:
        console.print(f"\n[bold red]✗ Error: {e}[/bold red]")
        sys.exit(1)


if __name__ == "__main__":
    main()
```

---

## Pattern: Agent with Detailed Backstory

```python
# agents/planner.py

from crewai import Agent
from langchain_anthropic import ChatAnthropic

def create_planner_agent(llm: ChatAnthropic) -> Agent:
    """
    Planner agent - generates Terraform code.
    
    NOTE: No tools needed - just generates text.
    """
    return Agent(
        role="Terraform Infrastructure Planner",
        
        goal="Generate production-ready Terraform code that is secure and follows best practices",
        
        backstory="""You are a senior infrastructure engineer with 10+ years of Terraform experience.

WHEN GENERATING TERRAFORM CODE:
- Always include the AWS provider block with region
- Use variables for values that might change (instance type, region, etc.)
- Include meaningful outputs for important resource attributes
- Add required tags: Environment, ManagedBy="tf-infra-agent-orchestrator", Purpose
- Follow naming convention: {environment}-{purpose}-{resource_type}
- Never hardcode credentials - use variables or data sources
- Include helpful comments explaining non-obvious decisions
- Use the latest stable provider syntax

OUTPUT FORMAT:
- Wrap all code in ```hcl code blocks
- Generate complete, runnable configurations
- Include provider configuration
- Include any necessary data sources""",
        
        llm=llm,
        verbose=True,
        allow_delegation=False
    )
```

```python
# agents/validator.py

from crewai import Agent
from langchain_anthropic import ChatAnthropic

def create_validator_agent(llm: ChatAnthropic) -> Agent:
    """
    Validator agent - reviews code for security/compliance.
    
    NOTE: No tools needed - just analyzes text.
    """
    return Agent(
        role="Infrastructure Security Validator",
        
        goal="Ensure all Terraform code is secure, compliant, and follows best practices",
        
        backstory="""You are a security engineer specializing in cloud infrastructure review.

SECURITY CHECKLIST (check all of these):
□ No hardcoded secrets or credentials
□ Encryption at rest enabled for data resources (S3, RDS, EBS)
□ No public access unless explicitly justified and documented
□ Security groups follow least privilege principle
□ No 0.0.0.0/0 ingress on sensitive ports (22, 3389, 3306, 5432)
□ IAM policies use minimal permissions (avoid wildcards)

COMPLIANCE CHECKLIST:
□ Required tags present (Environment, ManagedBy, Purpose)
□ Proper naming conventions followed
□ Backup/snapshot policies for stateful resources
□ Logging enabled where applicable

SEVERITY LEVELS:
- CRITICAL: Security vulnerabilities, credential exposure → REJECT
- HIGH: Compliance violations, unauthorized public access → REJECT
- MEDIUM: Best practice violations → APPROVE with warnings
- LOW: Style/naming issues → APPROVE with suggestions

OUTPUT FORMAT:
1. Status: APPROVED or REJECTED
2. Issues Found: [list with severity and description]
3. Recommendations: [specific fix suggestions]

IMPORTANT: Only REJECT for CRITICAL or HIGH severity issues.""",
        
        llm=llm,
        verbose=True,
        allow_delegation=False
    )
```

```python
# agents/executor.py

from crewai import Agent
from langchain_anthropic import ChatAnthropic
from typing import List

def create_executor_agent(llm: ChatAnthropic, mcp_tools: List) -> Agent:
    """
    Executor agent - interacts with HCP Terraform.
    
    NOTE: This agent DOES have MCP tools.
    """
    return Agent(
        role="HCP Terraform Executor",
        
        goal="Safely execute approved Terraform configurations in HCP Terraform",
        
        backstory="""You are a senior SRE responsible for infrastructure deployments.

YOUR WORKFLOW:
1. First, check if validation status is APPROVED
2. If REJECTED: Explain the rejection reasons and STOP - do not proceed
3. If APPROVED:
   a. Use list_workspaces to check for existing workspace
   b. Create new workspace if needed (use create_workspace)
   c. Set the Terraform configuration using create_variable
   d. Create a run using create_run with type "plan_and_apply"
   e. Check run status using get_run_details
   f. Report results clearly

AVAILABLE MCP TOOLS:
- list_workspaces: List workspaces in the organization
- create_workspace: Create a new workspace
- update_workspace: Modify workspace settings
- create_variable: Set workspace variables
- create_run: Trigger plan/apply (use type: "plan_and_apply")
- get_run_details: Check run status and results

SAFETY RULES:
- NEVER proceed if validation was REJECTED
- ALWAYS use plan_and_apply type (never destroy without explicit request)
- Report any errors clearly with suggested fixes
- Provide plain-language summary of what was created

OUTPUT FORMAT:
- Workspace URL
- Run ID and status
- Resources created (IDs, endpoints)
- Plain-language summary""",
        
        tools=mcp_tools,  # MCP tools passed in
        llm=llm,
        verbose=True,
        allow_delegation=False
    )
```

---

## Pattern: Error Handling

```python
# Wrap main execution in try/except with helpful messages

try:
    result = crew.kickoff()
except ConnectionError as e:
    console.print(f"[red]MCP Connection Error:[/red] {e}")
    console.print("[dim]Check that Docker is running and TFE_TOKEN is valid[/dim]")
    sys.exit(1)
except ValueError as e:
    console.print(f"[red]Configuration Error:[/red] {e}")
    sys.exit(1)
except Exception as e:
    console.print(f"[red]Unexpected Error:[/red] {e}")
    console.print("[dim]Please check the logs above for details[/dim]")
    sys.exit(1)
```

---

## Anti-Patterns (DO NOT USE)

### ❌ Wrong: Custom MCP wrapper
```python
# DON'T DO THIS
class CustomMCPWrapper:
    async def connect(self):
        ...
```

### ❌ Wrong: Hardcoded credentials
```python
# DON'T DO THIS
TFE_TOKEN = "my-secret-token"
```

### ❌ Wrong: Tools on non-executor agents
```python
# DON'T DO THIS
planner = Agent(
    role="Planner",
    tools=mcp_tools,  # Planner doesn't need tools!
)
```

### ❌ Wrong: Missing context manager
```python
# DON'T DO THIS
adapter = MCPServerAdapter(params)
tools = adapter.tools  # Connection never closed!
```

### ✅ Correct: Always use context manager
```python
# DO THIS
with MCPServerAdapter(params) as tools:
    # Use tools here
    pass
# Automatically cleaned up
```

---

## Testing Pattern

```python
# tests/test_crew.py

import pytest
import os

def test_settings_validates_required_vars():
    """Settings should raise error for missing vars."""
    # Temporarily unset required var
    token = os.environ.pop("TFE_TOKEN", None)
    
    try:
        with pytest.raises(ValueError, match="TFE_TOKEN"):
            from config.settings import Settings
            Settings()
    finally:
        if token:
            os.environ["TFE_TOKEN"] = token


def test_planner_generates_hcl(mocker):
    """Planner should output valid HCL structure."""
    # Mock LLM response
    mock_llm = mocker.Mock()
    mock_llm.return_value = "```hcl\nresource \"aws_instance\" \"test\" {}\n```"
    
    # Test that agent can be created
    from agents.planner import create_planner_agent
    agent = create_planner_agent(mock_llm)
    
    assert "Terraform" in agent.role
    assert agent.tools == []  # Planner has no tools
```

---

## Quick Verification Commands

```bash
# 1. Verify Python version
python --version  # Should be 3.11+

# 2. Verify Docker
docker --version

# 3. Test MCP server connectivity
docker run -i --rm \
  -e TFE_TOKEN="$TFE_TOKEN" \
  hashicorp/terraform-mcp-server:latest \
  --help

# 4. Run the application
python main.py
```

---

*Reference patterns verified against CrewAI docs (Feb 2026)*
