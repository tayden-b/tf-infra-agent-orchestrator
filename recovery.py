"""Pure helpers for the Executor's one-shot failure recovery.

Like ``approval``, this module imports nothing from crewai / MCP / settings so
the failure-detection and retry-prompt logic can be unit-tested on its own,
with no env vars, Docker, or LLM calls.

The orchestration in ``crew.py`` uses these to decide, after the Executor
runs, whether Terraform failed and — if so — to build a corrected request that
feeds the error back to the Planner for exactly one bounded retry.
"""

# Textual markers that indicate the Executor hit a Terraform error. Detection
# is best-effort: the Executor's final answer is an LLM summary, so we key off
# the structured "Apply status:" line it is told to emit plus the verbatim
# failure strings the CLI tools surface (see agents/terraform_cli_tool.py).
_FAILURE_MARKERS = (
    "apply status: failed",           # executor's own OUTPUT FORMAT status line
    "init failed",                    # TerraformInitAndPlanTool on init != 0
    "error acquiring the state lock",
    "error:",                         # terraform prefixes real diagnostics with this
)

# Cap how much of the (potentially huge) execution output we replay to the
# Planner. Terraform errors land at the end, so keep the tail.
_MAX_ERROR_CHARS = 2000


def execution_failed(executor_output: str) -> bool:
    """True if the Executor's report shows a Terraform failure.

    Conservative by design: an empty or missing report is not treated as a
    failure (there is nothing to retry against), and a clean "Apply status:
    succeeded" report contains none of the markers.
    """
    text = (executor_output or "").lower()
    return any(marker in text for marker in _FAILURE_MARKERS)


def _tail(text: str, limit: int = _MAX_ERROR_CHARS) -> str:
    """Return the last ``limit`` characters, prefixed if truncated."""
    text = text or ""
    if len(text) <= limit:
        return text
    return "...(truncated)...\n" + text[-limit:]


def build_retry_request(
    original_request: str, failed_hcl: str, executor_output: str
) -> str:
    """Augment the original request with the failed plan and its error.

    The result is fed to the Planner as a fresh request so it can produce a
    corrected configuration. The original intent stays at the top; the failure
    context is appended so the design isn't rewritten from scratch.
    """
    return (
        f"{original_request}\n\n"
        "NOTE: A previous attempt to provision this failed — Terraform "
        "returned an error. Produce a corrected configuration that fixes the "
        "specific error below. Change only what is needed to resolve it and "
        "keep the rest of the design intact.\n\n"
        "PREVIOUS TERRAFORM (this failed):\n"
        f"{failed_hcl or '(no HCL captured)'}\n\n"
        "ERROR / EXECUTION OUTPUT FROM THE FAILED ATTEMPT:\n"
        f"{_tail(executor_output) or '(no output captured)'}"
    )
