# tf-infra-agent-orchestrator
## Claude Code Build Instructions

> **Document Purpose**: Optimized instructions for Claude Code to build this project successfully. Emphasizes simplicity, verified patterns, and current documentation.

---

## 🎯 Project Summary (PRD)

**What**: Multi-agent system using CrewAI that accepts natural language infrastructure requests, generates Terraform code, validates it for security/compliance, and executes changes via HCP Terraform.

**Why**: Portfolio project demonstrating AI agent orchestration with real infrastructure automation.

**Core Flow**:
```
User Request → Planner Agent → Validator Agent → Executor Agent → HCP Terraform → AWS
```

**Success Criteria**:
- Natural language → working infrastructure
- Security validation before execution
- Real HCP Terraform integration via official MCP server
- Clean, understandable code

---

## 🔧 Tech Stack (VERIFIED)

| Component | Choice | Version | Notes |
|-----------|--------|---------|-------|
| Language | Python | >=3.10, <3.14 | CrewAI does NOT support 3.14+ |
| Agent Framework | CrewAI | Latest | Use `crewai` + `crewai-tools[mcp]` |
| LLM | Claude | claude-sonnet-4-20250514 | Via langchain-anthropic |
| MCP Server | hashicorp/terraform-mcp-server | Latest | **Docker only** |
| IaC Platform | HCP Terraform | Cloud | NOT local terraform CLI |
| CLI UX | Rich | Latest | Pretty terminal output |

### Dependencies (requirements.txt)
```
crewai
crewai-tools[mcp]
langchain-anthropic
python-dotenv
pydantic
pyyaml
rich
mcp
```

---

## 📁 Project Structure

```
tf-infra-agent-orchestrator/
├── main.py                    # CLI entry point
├── crew.py                    # CrewAI workflow definition
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
│
├── agents/
│   ├── __init__.py
│   ├── planner.py             # Generates Terraform HCL
│   ├── validator.py           # Security/compliance checks
│   └── executor.py            # HCP Terraform operations
│
├── config/
│   ├── __init__.py
│   ├── settings.py            # Environment config
│   └── compliance_rules.yaml  # Validation rules
│
└── tests/
    ├── __init__.py
    └── test_crew.py
```

---

## 🚨 Critical Technical Details

### MCP Server - What It Actually Does

**DO NOT ASSUME** the MCP server runs `terraform init/plan/apply` locally. It does NOT.

The `hashicorp/terraform-mcp-server`:
- Connects to HCP Terraform API
- Manages workspaces, variables, runs in the cloud
- Terraform execution happens in HCP Terraform, not locally

**Available MCP Tools** (from official docs):
- `list_workspaces` - List HCP Terraform workspaces
- `create_workspace` - Create new workspace
- `update_workspace` - Modify workspace settings
- `create_workspace_variable` - Set workspace variables (note: NOT `create_variable`)
- `create_run` - Trigger plan/apply (types: `plan_and_apply`, `refresh_state`, `plan_only`)
  ⚠️ `create_run` does NOT accept HCL config — code must live in a VCS repo connected to the workspace
- `get_run_details` - Check run status
- `search_providers` - Search Terraform Registry
- `get_provider_details` - Get provider documentation

### CrewAI MCP Integration - Two Valid Approaches

**Approach 1: MCPServerAdapter (RECOMMENDED for this project)**

This is the stable, well-documented approach:

```python
from crewai import Agent
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters
import os

# Define server params for Docker-based MCP server
server_params = StdioServerParameters(
    command="docker",
    args=[
        "run", "-i", "--rm",
        "-e", f"TFE_TOKEN={os.environ.get('TFE_TOKEN', '')}",
        "-e", f"TFE_ADDRESS={os.environ.get('TFE_ADDRESS', 'https://app.terraform.io')}",
        "hashicorp/terraform-mcp-server:latest"
    ],
    env={**os.environ}
)

# Use context manager for automatic cleanup
with MCPServerAdapter(server_params, connect_timeout=60) as mcp_tools:
    executor_agent = Agent(
        role="HCP Terraform Executor",
        goal="Execute Terraform operations",
        backstory="...",
        tools=mcp_tools,
        verbose=True
    )
    # Create crew and run...
```

**Approach 2: DSL mcps field (simpler but less control)**

```python
from crewai import Agent
from crewai.mcp import MCPServerStdio

agent = Agent(
    role="Executor",
    goal="...",
    backstory="...",
    mcps=[
        MCPServerStdio(
            command="docker",
            args=["run", "-i", "--rm", "-e", "TFE_TOKEN=...", "hashicorp/terraform-mcp-server:latest"],
            env={"TFE_TOKEN": "..."}
        )
    ]
)
```

**USE APPROACH 1** for this project - it provides better control over the MCP connection lifecycle.

### Environment Variables

```bash
# Required
ANTHROPIC_API_KEY=sk-ant-...         # Claude API key
TFE_TOKEN=...                        # HCP Terraform API token
HCP_ORG=your-org-name                # HCP Terraform organization

# Optional
TFE_ADDRESS=https://app.terraform.io # Default HCP address
HCP_PROJECT=default                  # HCP project name
```

---

## 📐 Architecture Pattern

### Agent Design (3 Agents - Keep It Simple)

| Agent | Has MCP Tools? | Purpose |
|-------|----------------|---------|
| **Planner** | ❌ No | Generates Terraform HCL code from natural language |
| **Validator** | ❌ No | Reviews code for security/compliance issues |
| **Executor** | ✅ Yes | Interacts with HCP Terraform via MCP |

**Why only Executor has MCP tools:**
- Planner just generates text (Terraform code)
- Validator just analyzes text
- Only Executor needs to call external APIs

### Task Flow

```python
# Sequential process - each task depends on previous
task_plan = Task(
    description="Generate Terraform code for: {user_request}",
    agent=planner,
    expected_output="Complete Terraform HCL code"
)

task_validate = Task(
    description="Review the Terraform code for security issues",
    agent=validator,
    context=[task_plan],  # Receives planner output
    expected_output="APPROVED or REJECTED with reasons"
)

task_execute = Task(
    description="If APPROVED, execute via HCP Terraform",
    agent=executor,
    context=[task_validate],  # Receives validation result
    expected_output="Execution report with resource details"
)
```

---

## 🔗 Official Documentation Links

**Reference these when implementing:**

| Resource | URL |
|----------|-----|
| CrewAI MCP Integration | https://docs.crewai.com/en/mcp/overview |
| CrewAI Agents | https://docs.crewai.com/en/concepts/agents |
| CrewAI Tasks | https://docs.crewai.com/en/concepts/tasks |
| HashiCorp Terraform MCP | https://github.com/hashicorp/terraform-mcp-server |
| HCP Terraform Docs | https://developer.hashicorp.com/terraform/cloud-docs |
| MCP Protocol | https://modelcontextprotocol.io/introduction |

---

## 🏗️ Build Order (Step by Step)

### Phase 1: Project Setup
1. Create project directory and structure
2. Create `requirements.txt`
3. Create `.env.example` with all required variables
4. Create `.gitignore` (include `.env`, `__pycache__`, `venv/`)
5. Create virtual environment and install dependencies

### Phase 2: Configuration
1. Create `config/settings.py` - load and validate env vars
2. Create `config/compliance_rules.yaml` - validation checklist

### Phase 3: Agents (No MCP yet)
1. Create `agents/planner.py` - Terraform code generation
2. Create `agents/validator.py` - Security review
3. Test both agents in isolation (mock inputs)

### Phase 4: MCP Integration
1. Verify Docker is running
2. Test MCP server manually: `docker run -i --rm -e TFE_TOKEN=... hashicorp/terraform-mcp-server:latest`
3. Create `agents/executor.py` with MCPServerAdapter
4. Test MCP connection and tool discovery

### Phase 5: Crew Assembly
1. Create `crew.py` - define tasks and crew
2. Wire up agent dependencies (context)
3. Test full workflow with simple request

### Phase 6: CLI Interface
1. Create `main.py` with Rich formatting
2. Add error handling and user feedback
3. Test end-to-end

---

## 💡 Implementation Guidelines

### Planner Agent

**Purpose**: Generate Terraform HCL from natural language.

**Key backstory elements**:
- Always include AWS provider block
- Use variables for changeable values
- Include required tags: Environment, ManagedBy, Purpose
- Never hardcode credentials
- Output complete, runnable configurations

**Output format**: Terraform code wrapped in ```hcl blocks

### Validator Agent

**Purpose**: Security and compliance review.

**Validation checklist** (include in backstory):
- No hardcoded secrets
- Encryption at rest for data resources
- No public access unless justified
- Security groups follow least privilege
- No 0.0.0.0/0 on sensitive ports (22, 3389, etc.)

**Output format**:
```
Status: APPROVED | REJECTED
Issues: [list with severity levels]
Recommendations: [specific fixes]
```

**Rule**: REJECT only for CRITICAL/HIGH issues. APPROVE with warnings for MEDIUM/LOW.

### Executor Agent

**Purpose**: Execute approved changes via HCP Terraform.

**Workflow** (include in backstory):
1. Check validation status - STOP if REJECTED
2. List existing workspaces
3. Create/update workspace as needed
4. ⚠️ Configuration upload is NOT possible via MCP tools — code must be
   committed to a VCS repo connected to the workspace. Guide the user if needed.
5. Set any variables with `create_workspace_variable`
6. Create run (type: plan_and_apply)
7. Report results

**MCP tools to use**:
- `list_workspaces`
- `create_workspace`
- `get_workspace_details`
- `create_workspace_variable`
- `create_run`
- `get_run_details`

---

## ⚠️ Common Pitfalls to Avoid

### Wrong MCP Package
❌ `@modelcontextprotocol/server-terraform` - DOES NOT EXIST
✅ `hashicorp/terraform-mcp-server` - Official HashiCorp package

### Wrong Execution Model
❌ MCP server runs `terraform init/plan/apply` locally
✅ MCP server calls HCP Terraform API; execution is cloud-based

### MCP Connection Issues
❌ Not using context manager - connection leaks
✅ Always use `with MCPServerAdapter(...) as tools:`

### Missing Environment Variables
❌ Hardcoding tokens or addresses
✅ Load from environment with validation on startup

### Over-Engineering
❌ Creating custom MCP wrappers, async handlers, etc.
✅ Use CrewAI's built-in MCPServerAdapter directly

### Agent Tool Assignment
❌ Giving MCP tools to all agents
✅ Only Executor agent needs MCP tools

---

## ✅ Validation Checklist

Before considering the project complete:

- [ ] `python main.py` runs without errors
- [ ] Environment variables validated on startup
- [ ] MCP server connects successfully
- [ ] Planner generates valid Terraform HCL
- [ ] Validator correctly identifies security issues
- [ ] Validator blocks obviously bad configs (public S3, etc.)
- [ ] Executor creates workspace in HCP Terraform
- [ ] Executor triggers run successfully
- [ ] Error messages are clear and helpful
- [ ] Code is simple and readable

---

## 🧪 Test Scenarios

### Scenario 1: Happy Path
**Input**: "Create a small EC2 instance for testing"
**Expected**: 
- Planner generates EC2 + security group code
- Validator approves (no security issues)
- Executor creates workspace and triggers run

### Scenario 2: Security Rejection
**Input**: "Create an S3 bucket with public read access"
**Expected**:
- Planner generates S3 with public ACL
- Validator REJECTS (security violation)
- Executor skips execution, explains rejection

### Scenario 3: Missing Credentials
**Input**: Any request with TFE_TOKEN not set
**Expected**:
- Startup error with clear message
- No crash, graceful exit

---

## 📝 File Templates

### .env.example
```bash
# Required
ANTHROPIC_API_KEY=sk-ant-xxxxx
TFE_TOKEN=your-hcp-terraform-token
HCP_ORG=your-organization-name

# Optional
TFE_ADDRESS=https://app.terraform.io
HCP_PROJECT=default
```

### .gitignore
```
.env
__pycache__/
*.pyc
venv/
.venv/
*.egg-info/
dist/
build/
.pytest_cache/
```

### config/compliance_rules.yaml
```yaml
required_tags:
  - Environment
  - ManagedBy
  - Purpose

security_checks:
  - No hardcoded credentials
  - Encryption at rest for S3, RDS, EBS
  - No public database access
  - Security groups follow least privilege
  - No 0.0.0.0/0 on ports 22, 3389, 3306, 5432

severity_levels:
  CRITICAL: Security vulnerabilities, credential exposure
  HIGH: Compliance violations, public access
  MEDIUM: Best practice violations
  LOW: Style/naming issues
```

---

## 🎓 Key Learnings for Claude Code

1. **Simplicity wins** - 3 agents, not 4. One MCP connection, not multiple.

2. **Use verified patterns** - MCPServerAdapter with context manager is the stable pattern.

3. **Reference official docs** - When unsure, check the URLs provided above.

4. **Test incrementally** - Each agent should work in isolation before integration.

5. **Environment-first** - Validate all env vars before doing anything else.

6. **Clear separation** - Only Executor needs external tools; others just process text.

7. **Graceful failures** - Every error should produce a helpful message.

---

## 📚 Additional Context for Claude Code

**DO NOT:**
- Create custom MCP protocol implementations
- Use async/await patterns unless CrewAI requires it
- Add unnecessary abstraction layers
- Hardcode any tokens or credentials
- Assume local terraform CLI is available

**DO:**
- Use CrewAI's built-in patterns exactly as documented
- Keep agent backstories focused and specific
- Use Rich for all terminal output
- Validate inputs before processing
- Include helpful comments explaining non-obvious code

**WHEN STUCK:**
- Check the official CrewAI MCP docs: https://docs.crewai.com/en/mcp/overview
- Check HashiCorp MCP server README: https://github.com/hashicorp/terraform-mcp-server
- Simplify - if something seems complex, there's probably an easier way

---

*Document generated: February 2026*
*Based on verified CrewAI and HashiCorp documentation*
