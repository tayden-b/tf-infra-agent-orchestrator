"""Custom CrewAI tools that wrap the Terraform CLI.

These tools sit alongside the MCP tools on the Executor agent.  MCP handles
workspace management (create, attach variable sets); these tools handle the
Terraform lifecycle (init → plan → apply) using the local CLI with a remote
backend pointed at HCP Terraform.

Shared working directory
------------------------
Both tools share ``_TF_WORK_DIR``.  ``TerraformInitAndPlanTool`` creates it
and writes config; ``TerraformApplyTool`` operates in the same directory.

Backend block
-------------
``TerraformInitAndPlanTool`` prepends a ``cloud {}`` block to the
Planner's HCL before writing ``main.tf``.  Terraform does not allow variables
in backend blocks, so the workspace name is injected here — the Planner must
NOT include a backend block.
"""

import os
import subprocess
from pathlib import Path
from tempfile import gettempdir

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Shared state — both tools operate on the same directory
# ---------------------------------------------------------------------------
_TF_WORK_DIR = Path(gettempdir()) / "tf-infra-agent-work"


# ---------------------------------------------------------------------------
# Tool 1 — write config, init, plan
# ---------------------------------------------------------------------------
class _InitAndPlanInput(BaseModel):
    hcl_content: str = Field(
        ...,
        description=(
            "The full Terraform HCL produced by the Planner.  Strip any "
            "```hcl / ``` markdown fences before passing.  Do NOT include a "
            "backend block — this tool adds one automatically."
        ),
    )
    workspace_name: str = Field(
        ..., description="The HCP Terraform workspace to target."
    )
    org_name: str = Field(
        ..., description="The HCP Terraform organization name."
    )


class TerraformInitAndPlanTool(BaseTool):
    name: str = "terraform_init_and_plan"
    description: str = (
        "Write Terraform HCL to disk (a cloud {} block pointing to "
        "the given HCP workspace is added automatically), then run "
        "'terraform init' and 'terraform plan'.  Both execute remotely in "
        "HCP Terraform.  Call this AFTER the workspace exists and the AWS "
        "variable set has been attached."
    )
    args_schema: type[BaseModel] = _InitAndPlanInput

    def _run(self, hcl_content: str, workspace_name: str, org_name: str) -> str:
        # --- working directory ---
        _TF_WORK_DIR.mkdir(parents=True, exist_ok=True)
        for f in _TF_WORK_DIR.glob("*.tf"):
            f.unlink()

        # --- strip markdown fences the Planner wraps around HCL ---
        hcl = hcl_content.strip()
        if hcl.startswith("```"):
            hcl = hcl.split("\n", 1)[1] if "\n" in hcl else ""
        if hcl.endswith("```"):
            hcl = hcl.rsplit("```", 1)[0]
        hcl = hcl.strip()

        # --- ensure provider block exists (LLM sometimes omits it) ----------
        if 'provider "aws"' not in hcl and "provider \"aws\"" not in hcl:
            provider_block = (
                'provider "aws" {\n'
                '  region = "us-west-2"\n'
                '}\n\n'
            )
            hcl = provider_block + hcl

        # --- prepend cloud block (all f-strings: {{ / }} → literal { / }) ----
        cloud_block = (
            f'terraform {{\n'
            f'  cloud {{\n'
            f'    organization = "{org_name}"\n'
            f'    workspaces {{\n'
            f'      name         = "{workspace_name}"\n'
            f'    }}\n'
            f'  }}\n'
            f'}}\n\n'
        )
        (_TF_WORK_DIR / "main.tf").write_text(cloud_block + hcl)

        # --- shared env (TFE_TOKEN needed for backend auth) ---
        env = {**os.environ, "TFE_TOKEN": os.environ.get("TFE_TOKEN", "")}

        # --- terraform init ---
        init = subprocess.run(
            ["terraform", "init", "-no-color", "-input=false"],
            capture_output=True, text=True, cwd=str(_TF_WORK_DIR), env=env,
        )
        if init.returncode != 0:
            return (
                f"INIT FAILED (exit {init.returncode}):\n"
                f"{init.stdout}\n{init.stderr}"
            )

        # --- terraform plan ---
        plan = subprocess.run(
            ["terraform", "plan", "-no-color", "-input=false"],
            capture_output=True, text=True, cwd=str(_TF_WORK_DIR), env=env,
        )
        out = (
            f"--- INIT (exit {init.returncode}) ---\n{init.stdout}\n"
            f"--- PLAN (exit {plan.returncode}) ---\n{plan.stdout}"
        )
        if plan.stderr:
            out += f"\n--- PLAN STDERR ---\n{plan.stderr}"
        return out


# ---------------------------------------------------------------------------
# Tool 2 — apply
# ---------------------------------------------------------------------------
class _ApplyInput(BaseModel):
    confirm: str = Field(
        ...,
        description=(
            "Must be exactly 'yes' to proceed.  This triggers a real "
            "infrastructure change in HCP Terraform."
        ),
    )


class TerraformApplyTool(BaseTool):
    name: str = "terraform_apply"
    description: str = (
        "Run 'terraform apply' in the working directory set up by "
        "terraform_init_and_plan.  Call this ONLY after the plan looks "
        "correct.  Execution happens remotely in HCP Terraform — AWS "
        "credentials come from the variable set attached to the workspace."
    )
    args_schema: type[BaseModel] = _ApplyInput

    def _run(self, confirm: str) -> str:
        if confirm.strip().lower() != "yes":
            return "Apply cancelled — confirm was not 'yes'."
        if not _TF_WORK_DIR.exists():
            return "ERROR: working directory missing. Run terraform_init_and_plan first."

        env = {**os.environ, "TFE_TOKEN": os.environ.get("TFE_TOKEN", "")}
        result = subprocess.run(
            ["terraform", "apply", "-auto-approve", "-no-color", "-input=false"],
            capture_output=True, text=True, cwd=str(_TF_WORK_DIR), env=env,
        )
        out = result.stdout
        if result.stderr:
            out += f"\n--- STDERR ---\n{result.stderr}"
        out += f"\n--- EXIT CODE: {result.returncode} ---"
        return out


# ---------------------------------------------------------------------------
# Tool 3 — destroy (teardown)
# ---------------------------------------------------------------------------
class _DestroyInput(BaseModel):
    confirm: str = Field(
        ...,
        description=(
            "Must be exactly 'yes' to proceed.  This DESTROYS the resources "
            "tracked in the workspace state — it is irreversible."
        ),
    )


class TerraformDestroyTool(BaseTool):
    name: str = "terraform_destroy"
    description: str = (
        "Run 'terraform destroy' in the working directory set up by "
        "terraform_init_and_plan, tearing down everything in the workspace "
        "state.  Call this only on an explicit teardown request, after init "
        "has pointed the directory at the workspace.  Runs remotely in HCP "
        "Terraform using the workspace's variable set."
    )
    args_schema: type[BaseModel] = _DestroyInput

    def _run(self, confirm: str) -> str:
        if confirm.strip().lower() != "yes":
            return "Destroy cancelled — confirm was not 'yes'."
        if not _TF_WORK_DIR.exists():
            return "ERROR: working directory missing. Run terraform_init_and_plan first."

        env = {**os.environ, "TFE_TOKEN": os.environ.get("TFE_TOKEN", "")}
        result = subprocess.run(
            ["terraform", "destroy", "-auto-approve", "-no-color", "-input=false"],
            capture_output=True, text=True, cwd=str(_TF_WORK_DIR), env=env,
        )
        out = result.stdout
        if result.stderr:
            out += f"\n--- STDERR ---\n{result.stderr}"
        out += f"\n--- EXIT CODE: {result.returncode} ---"
        return out
