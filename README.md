# tf-infra-agent-orchestrator

A multi-agent system that turns natural-language infrastructure requests into
real AWS resources.  You describe what you need; three CrewAI agents collaborate
to generate the Terraform code, security-review it, and provision it — all
without you writing a single line of HCL.

```
"Create a private EC2 instance in a VPC"
        │
        ▼
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Planner   │────▶│  Validator  │────▶│  Executor   │
│  generates  │     │  reviews &  │     │  provisions │
│  Terraform  │     │  approves   │     │  on HCP TF  │
└─────────────┘     └─────────────┘     └─────────────┘
```

---

## How the agents work together

This is the core of the project, so it gets the most space.

### The CrewAI model

[CrewAI](https://docs.crewai.com) is the orchestration framework.  The three
key primitives are:

| Primitive | What it is |
|-----------|------------|
| **Agent** | An LLM with a role, a goal, a backstory (system prompt), and an optional set of tools it can call. |
| **Task** | A unit of work assigned to an agent.  It has a description and an `expected_output`. |
| **Crew** | The collection of agents and tasks, wired into a process (sequential in this project). |

When you call `crew.kickoff()`, CrewAI runs each task in order.  Each task's
output is automatically passed as context to the next task — that's how the
Planner's HCL reaches the Validator, and how the Validator's verdict reaches
the Executor, with no glue code required.

### Agent 1 — Planner (`agents/planner.py`)

**Role:** Generate Terraform HCL from a natural-language request.

**Tools:** None.  This agent only produces text.

**How it's prompted:** The backstory tells the LLM exactly what a good
Terraform config looks like: required tags (`Environment`, `ManagedBy`,
`Purpose`), variable usage, output blocks, and the constraint that it must
*not* include a backend block (the Executor handles that).  The expected output
format is a single `` ```hcl `` code fence so downstream agents can parse it
reliably.

**Why no tools:** The Planner's entire job is text generation.  Giving it API
access would add latency and failure modes with no benefit.

### Agent 2 — Validator (`agents/validator.py`)

**Role:** Security and compliance review of the Planner's output before
anything touches a real cloud account.

**Tools:** None.  Pure text analysis.

**How it's prompted:** The backstory is *data-driven* — it is assembled at
runtime from `config/compliance_rules.yaml` by the `_format_backstory()`
function.  This means you can change security policy by editing YAML; no Python
changes required.  The rules include:

- No hardcoded credentials (CRITICAL)
- Encryption at rest on S3 / RDS / EBS (HIGH)
- No unjustified public access (HIGH)
- Least-privilege security groups (HIGH)
- No `0.0.0.0/0` on SSH, RDP, MySQL, PostgreSQL (CRITICAL)
- No wildcard IAM actions or resources (HIGH)

The backstory also specifies the decision rule: any CRITICAL or HIGH finding
flips the status to `REJECTED`.  The Executor reads that word and stops if it
sees it.

**Why data-driven policy:** Compliance rules change.  Embedding them in Python
strings would make every policy update a code change.  The YAML → backstory
pipeline keeps policy and code decoupled.

### Agent 3 — Executor (`agents/executor.py`)

**Role:** Take an APPROVED configuration and actually provision it on HCP
Terraform.

**Tools:** This is the only agent with tools, and it has two categories:

#### MCP tools (workspace management)

The project connects to HashiCorp's official
[terraform-mcp-server](https://github.com/hashicorp/terraform-mcp-server)
Docker image.  That server speaks the
[Model Context Protocol](https://modelcontextprotocol.io) and exposes the HCP
Terraform API as callable tools.  Six of the ~39 available tools are whitelisted
for this project:

| Tool | What it does |
|------|--------------|
| `list_workspaces` | List existing workspaces in the org |
| `create_workspace` | Create a new workspace |
| `get_workspace_details` | Retrieve a workspace's ID and metadata |
| `list_variable_sets` | List variable sets (used to find AWS credentials) |
| `attach_variable_set_to_workspaces` | Attach a variable set to a workspace |
| `get_run_details` | Poll a run's status |

#### CLI tools (Terraform lifecycle)

Two custom tools built on CrewAI's `BaseTool`:

| Tool | What it does |
|------|--------------|
| `terraform_init_and_plan` | Writes HCL to disk, injects the `cloud {}` backend block, runs `terraform init` then `terraform plan`. Both commands execute remotely on HCP Terraform. |
| `terraform_apply` | Runs `terraform apply`.  Requires an explicit `confirm="yes"` — a safety gate so the LLM can't accidentally destroy infrastructure. |

#### Why two categories of tools?

HCP Terraform's MCP server manages *workspaces and metadata* but cannot run
`terraform init/plan/apply` directly.  The local Terraform CLI can do that, but
only if it has a backend pointed at the right workspace.  The hybrid approach
combines both: MCP sets up the workspace and attaches the AWS credential
variable set; the CLI tools do the init/plan/apply against that workspace via
the `cloud {}` backend.  No VCS repo or webhook is needed.

#### The Executor's workflow (in order)

1. Read the Validator's report.  If `REJECTED` — stop, explain why, call nothing.
2. `list_workspaces` — see what already exists.
3. `create_workspace` — create a new one with a short descriptive name.
4. `list_variable_sets` — find the one named "AWS CREDS", note its ID.
5. `attach_variable_set_to_workspaces` — attach it using the workspace ID from step 3.
6. `terraform_init_and_plan` — pass the Planner's HCL, the workspace name, and the org name.  The tool strips markdown fences, injects a provider block if the LLM forgot one, prepends the `cloud {}` block, and runs init + plan.
7. Review the plan output.  If it looks correct, call `terraform_apply(confirm="yes")`.
8. Report results back to the user.

### How context flows between agents

```
task_plan (Planner)
    │  output: HCL code
    ▼
task_validate (Validator)          context=[task_plan]
    │  output: APPROVED/REJECTED report
    ▼
task_execute (Executor)            context=[task_validate]
    │  output: workspace name, run ID, status
    ▼
  user sees the result
```

Each `Task` declares which previous tasks it needs via the `context` parameter.
CrewAI automatically includes those outputs in the prompt when the task runs.
The Executor sees the Validator's full report (which itself quoted the Planner's
HCL), so it has everything it needs without explicit data passing in code.

### The MCP connection lifecycle

The MCP server runs inside a Docker container.  The connection is managed by
CrewAI's `MCPServerAdapter` context manager in `crew.py`:

```python
with MCPServerAdapter(server_params, connect_timeout=60) as mcp_tools:
    # container is running, tools are live
    executor = create_executor_agent(llm, mcp_tools + cli_tools)
    crew = Crew(...)
    crew.kickoff()
# context manager exits → container stops, connection cleaned up
```

The Planner and Validator are created *outside* the context manager because they
don't need MCP.  Only the Executor is created inside it, and only for as long as
the crew is running.  This keeps the Docker container alive for exactly the time
it's needed and nothing more.

### Schema sanitization

The MCP server's tool schemas contain artifacts that OpenAI's strict function-
calling validation rejects (`anyOf: []`, `enum: null`, `properties: {}`, etc.).
Three helper functions in `crew.py` fix this before the tools reach the LLM:

- `_clean_schema()` — recursively strips null/empty fields
- `_ensure_property_types()` — adds missing `type` fields where possible; drops
  optional parameters that can't be reliably typed (to prevent the LLM from
  sending wrong-typed values)
- `_patch_tool_schemas()` — monkey-patches `model_json_schema` on each tool so
  the cleaned schema is what CrewAI serializes

---

## Project layout

```
tf-infra-agent-orchestrator/
│
├── main.py                        # CLI entry point (Rich UI)
├── crew.py                        # Crew assembly: LLM, MCP connection,
│                                  #   schema sanitization, task definitions
│
├── agents/
│   ├── planner.py                 # Agent 1 — HCL generation
│   ├── validator.py               # Agent 2 — security review
│   ├── executor.py                # Agent 3 — HCP Terraform operations
│   └── terraform_cli_tool.py      # Custom BaseTool subclasses (init/plan/apply)
│
├── config/
│   ├── settings.py                # Env-var validation + compliance YAML loader
│   └── compliance_rules.yaml      # Security policy (single source of truth)
│
├── tests/
│   └── test_crew.py               # 35 structural tests (no API calls)
│
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Getting started

### Prerequisites

- Python 3.10+
- Docker (for the HashiCorp Terraform MCP server)
- Terraform CLI installed locally
- An HCP Terraform account with an organization and an API token
- An OpenAI API key
- AWS credentials stored as an Environment-type variable set in your HCP
  Terraform org

### Setup

```bash
git clone <repo-url>
cd tf-infra-agent-orchestrator

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# edit .env — fill in OPENAI_API_KEY, TFE_TOKEN, HCP_ORG
```

### Run

```bash
source venv/bin/activate
python main.py
# or pass the request directly:
python main.py "Create a private EC2 instance in a VPC"
```

The CLI takes your infrastructure request (as an argument or interactive
prompt), then the Planner and Validator run.  It stops there and shows you the
generated Terraform, the validator's verdict, and a rough monthly cost estimate,
and applies nothing until you confirm.  The Docker MCP server only starts once
you approve, so a plan you reject never touches HCP Terraform.  A plan the
validator rejects is never offered for apply at all.

The cost estimate comes from a static us-east-1 on-demand price table in
`cost.py` — no Infracost binary, no API key, no `terraform plan`, none of which
exist at the point the gate runs.  It is there to answer "is this $8/month or
$800/month?", not to be an invoice.  Resources it can't price (S3 and anything
usage-based) are listed and left out of the total rather than counted as zero.

Pass `--auto-apply` to skip the prompt and apply as soon as validation passes —
off by default, since the approval gate is the safe path:

```bash
python main.py "Create a private EC2 instance in a VPC" --auto-apply
```

To tear down what you provisioned so demo resources don't linger, pass
`--destroy` with the workspace name.  The same request regenerates the config,
then the run goes through the same approval gate — you confirm before anything
is destroyed:

```bash
python main.py "Create a private EC2 instance in a VPC" --destroy ec2-testing-dev
```

Progress is streamed to the terminal via Rich.

### Tests

```bash
pytest tests/ -v
```

Most tests are structural — they verify agent wiring, backstory content, and
tool schemas without making any LLM or API calls (a dummy OpenAI key is
injected so `Settings` validation passes).  `test_approval_gate.py` and
`test_cost.py` add unit tests for the approval-gate logic (verdict parsing, HCL
extraction, the review summary) and the cost estimator, which import no LLM or
Docker dependencies at all.

`tests/fixtures/static_site.tf` is a second resource pattern — an S3 +
CloudFront static site rather than the EC2/VPC shape everything else assumes.
The cost estimator and the deterministic compliance checker both run against
it, which is how I found that the tag check was demanding tags on resource
types that don't accept any.  Proving the *Planner* generalizes still needs a
live run; this only proves the checks around it do.

---

## Environment variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENAI_API_KEY` | Yes | — | OpenAI API key (routes through CrewAI / LiteLLM) |
| `TFE_TOKEN` | Yes | — | HCP Terraform API token |
| `HCP_ORG` | Yes | — | HCP Terraform organization name |
| `TFE_ADDRESS` | No | `https://app.terraform.io` | HCP Terraform endpoint (change only for Terraform Enterprise) |
| `HCP_PROJECT` | No | `default` | HCP project name |

---

## Security policy

Policy lives in `config/compliance_rules.yaml`.  The Validator agent's prompt
is generated from this file at startup — edit the YAML and the policy changes
take effect on the next run.  No code changes needed.

The rejection threshold (currently CRITICAL and HIGH) is also configurable in
the same file via the `rejection_threshold` list.

---

## Tech stack

| Layer | Technology |
|-------|-----------|
| Agent orchestration | [CrewAI](https://docs.crewai.com) |
| LLM | OpenAI GPT-4o-mini (via CrewAI / LiteLLM) |
| IaC platform | [HCP Terraform](https://developer.hashicorp.com/terraform/cloud-docs) |
| MCP server | [hashicorp/terraform-mcp-server](https://github.com/hashicorp/terraform-mcp-server) (Docker) |
| Terminal UI | [Rich](https://github.com/Textualize/rich) |
| Config | python-dotenv, PyYAML, Pydantic |
