"""CLI entry point for tf-infra-agent-orchestrator.

Validates the environment (via settings import), prompts the user for an
infrastructure request, hands off to crew.py, and displays the result.
By default the crew stops after validation and waits for the operator to
approve before anything is applied; ``--auto-apply`` skips that gate.
All terminal output goes through Rich.
"""

import argparse
import sys

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from config.settings import settings  # validates env vars — fails fast here
from crew import run_infrastructure_crew

console = Console()


def _parse_args():
    parser = argparse.ArgumentParser(
        prog="tf-infra-agent-orchestrator",
        description=(
            "Turn a natural-language infra request into reviewed, "
            "approved Terraform."
        ),
    )
    parser.add_argument(
        "request",
        nargs="?",
        help="Infrastructure request. Prompted for interactively if omitted.",
    )
    parser.add_argument(
        "--auto-apply",
        action="store_true",
        help=(
            "Apply as soon as validation passes, skipping the approval "
            "prompt. Off by default — the approval gate is the safe path."
        ),
    )
    return parser.parse_args()


def _confirm_apply(summary: str) -> bool:
    """Show the plan summary and ask the operator whether to apply it."""
    console.print(
        Panel(summary, title="Plan — review before apply", border_style="yellow")
    )
    return Confirm.ask(
        "[bold yellow]Apply this plan?[/bold yellow]", default=False
    )


def main():
    args = _parse_args()
    # --- welcome banner ---------------------------------------------------
    console.print(
        Panel.fit(
            "[bold cyan]tf-infra-agent-orchestrator[/bold cyan]\n"
            "[dim]Multi-agent Terraform infrastructure automation[/dim]",
            title="Welcome",
        )
    )

    # Show active config so the user knows which org / address is in use
    console.print(f"\n[dim]HCP Organisation : {settings.hcp_org}[/dim]")
    console.print(f"[dim]HCP Address      : {settings.tfe_address}[/dim]\n")

    # --- get the request --------------------------------------------------
    user_request = args.request or Prompt.ask(
        "[bold yellow]What infrastructure do you need?[/bold yellow]"
    )

    if not user_request.strip():
        console.print("[red]No request provided. Exiting.[/red]")
        sys.exit(1)

    # Echo back what we're about to do
    console.print(
        Panel(
            f"[blue]Processing:[/blue] {user_request}",
            title="Request",
        )
    )

    if args.auto_apply:
        console.print(
            "[yellow]--auto-apply set: applying without an approval prompt.[/yellow]"
        )

    # --- run the crew -----------------------------------------------------
    try:
        result = run_infrastructure_crew(
            user_request=user_request,
            organization=settings.hcp_org,
            auto_apply=args.auto_apply,
            approval_callback=_confirm_apply,
        )

        console.print("\n[bold green]✓ Completed[/bold green]")
        console.print(Panel(result, title="Result"))

    except ConnectionError as e:
        console.print(f"\n[bold red]MCP Connection Error:[/bold red] {e}")
        console.print(
            "[dim]Check that Docker is running and TFE_TOKEN is valid.[/dim]"
        )
        sys.exit(1)
    except ValueError as e:
        console.print(f"\n[bold red]Configuration Error:[/bold red] {e}")
        sys.exit(1)
    except Exception as e:
        console.print(f"\n[bold red]Error:[/bold red] {e}")
        console.print("[dim]Check the output above for details.[/dim]")
        sys.exit(1)


if __name__ == "__main__":
    main()
