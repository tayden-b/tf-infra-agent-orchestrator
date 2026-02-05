"""CLI entry point for tf-infra-agent-orchestrator.

Validates the environment (via settings import), prompts the user for an
infrastructure request, hands off to crew.py, and displays the result.
All terminal output goes through Rich.
"""

import sys

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from config.settings import settings  # validates env vars — fails fast here
from crew import run_infrastructure_crew

console = Console()


def main():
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
    user_request = Prompt.ask(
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

    # --- run the crew -----------------------------------------------------
    try:
        result = run_infrastructure_crew(
            user_request=user_request,
            organization=settings.hcp_org,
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
