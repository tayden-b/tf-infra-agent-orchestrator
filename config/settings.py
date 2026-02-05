"""
Centralized configuration for tf-infra-agent-orchestrator.

Required environment variables are validated immediately when this module is
first imported.  If any are missing the application exits with a clear error
message pointing the user to .env.example.

The compliance_rules attribute exposes the parsed content of
config/compliance_rules.yaml so that agents (particularly the validator)
can consume policy in a data-driven way.

NOTE FOR TESTS: The module-level `settings` singleton is created on first
import, which triggers validation.  Unit tests that need to exercise Settings
directly should instantiate Settings() themselves after setting the necessary
environment variables — do not rely on the singleton.
"""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Load .env file into os.environ if it exists.  No-op otherwise.
# ---------------------------------------------------------------------------
load_dotenv()

# Absolute path to the compliance rules YAML, derived from this file's
# location so it works regardless of the current working directory.
_RULES_PATH = Path(__file__).resolve().parent / "compliance_rules.yaml"


class Settings:
    """Load and validate all configuration on instantiation."""

    def __init__(self):
        # --- required env vars (app cannot function without these) ---
        self.openai_api_key: str = self._require("OPENAI_API_KEY")
        self.tfe_token: str = self._require("TFE_TOKEN")
        self.hcp_org: str = self._require("HCP_ORG")

        # --- optional env vars (sensible defaults provided) ---
        self.tfe_address: str = os.environ.get(
            "TFE_ADDRESS", "https://app.terraform.io"
        )
        self.hcp_project: str = os.environ.get("HCP_PROJECT", "default")

        # --- compliance policy loaded from YAML ---
        self.compliance_rules: dict = self._load_compliance_rules()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _require(key: str) -> str:
        """Return the value of a required env var or raise ValueError."""
        value = os.environ.get(key)
        if not value:
            raise ValueError(
                f"\n  Missing required environment variable: {key}\n"
                f"  1. Copy .env.example  →  .env\n"
                f"  2. Set {key} in .env\n"
            )
        return value

    @staticmethod
    def _load_compliance_rules() -> dict:
        """Parse config/compliance_rules.yaml and return its contents."""
        if not _RULES_PATH.exists():
            raise FileNotFoundError(
                f"\n  Compliance rules file not found at:\n"
                f"    {_RULES_PATH}\n"
                f"  It should ship with the repository.\n"
            )
        with open(_RULES_PATH) as fh:
            rules = yaml.safe_load(fh)

        # Basic sanity check so a malformed YAML is caught early.
        for key in ("required_tags", "security_checks", "severity_levels", "rejection_threshold"):
            if key not in rules:
                raise ValueError(
                    f"\n  compliance_rules.yaml is missing required key: {key}\n"
                )
        return rules


# ---------------------------------------------------------------------------
# Module-level singleton — triggers validation on first import.
# ---------------------------------------------------------------------------
settings = Settings()
