"""Command-line entry point.

Commands are added phase by phase, following specs/data-product-spec/plan.md.
"""

from __future__ import annotations

import typer

from dpspec import __version__
from dpspec.schemas import sources

app = typer.Typer(
    name="dpspec",
    help="Lint, test, and translate data product specifications.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"dpspec {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Lint, test, and translate data product specifications."""


@app.command()
def standards() -> None:
    """List the pinned standards and the commits their schemas come from."""
    for source in sources().values():
        typer.echo(f"{source.standard} {source.version}\t{source.repository}@{source.commit[:12]}")
