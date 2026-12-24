"""Command-line entry point (spec FR-030 to FR-035).

Exit codes: 0 no findings at or above the threshold, 1 findings, 2 tool or
usage error.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer

from dpspec import __version__
from dpspec.lint import lint as run_lint
from dpspec.report import Format, to_github, to_json, to_sections, to_text
from dpspec.scaffold import ScaffoldError, scaffold
from dpspec.schemas import sources

EXIT_OK, EXIT_FINDINGS, EXIT_ERROR = 0, 1, 2

app = typer.Typer(
    name="dpspec",
    help="Lint, test, and translate data product specifications.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"dpspec {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """Lint, test, and translate data product specifications."""


def _report_selection(base: str | None, products: set[str] | None) -> None:
    """Say on stderr which products --affected-since selected (FR-072)."""
    if base is not None and products is not None:
        names = ", ".join(sorted(products)) or "none"
        typer.echo(f"Products affected since {base}: {names}", err=True)


def _annotation_prefix(root: Path) -> str:
    """``root`` relative to the git top level, so annotations name repository paths.

    GitHub attaches an annotation to a pull request file only when its path is
    relative to the repository root, wherever the command runs from. Outside a
    git repository, paths are relative to the current directory.
    """
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
        return root.resolve().relative_to(Path(top).resolve()).as_posix()
    except (OSError, ValueError, subprocess.SubprocessError):
        return os.path.relpath(root.resolve(), Path.cwd().resolve()).replace(os.sep, "/")


def _fail(message: str) -> typer.Exit:
    typer.echo(f"dpspec: {message}", err=True)
    return typer.Exit(EXIT_ERROR)


@app.command()
def standards() -> None:
    """List the pinned standards and the commits their schemas come from."""
    for source in sources().values():
        typer.echo(f"{source.standard} {source.version}\t{source.repository}@{source.commit[:12]}")


@app.command()
def init(
    name: Annotated[str, typer.Argument(help="Display name of the product.")],
    directory: Annotated[
        Path | None, typer.Option("--directory", "-d", help="Target directory. Default: ./<id>.")
    ] = None,
    owner: Annotated[str, typer.Option(help="Owner's username or email.")] = "owner@example.com",
    domain: Annotated[str, typer.Option(help="Business domain.")] = "TODO",
) -> None:
    """Scaffold a product with linked business, technical, and contract documents."""
    try:
        from dpspec.scaffold import slugify

        target = directory or Path(slugify(name))
        written = scaffold(target, name, owner=owner, domain=domain)
    except (ScaffoldError, OSError) as error:
        raise _fail(str(error)) from error
    for path in written:
        typer.echo(f"created {path}")


@app.command()
def lint(
    root: Annotated[
        Path, typer.Argument(help="Repository or directory to lint.", file_okay=False)
    ] = Path("."),
    output: Annotated[Format, typer.Option("--format", "-f", help="Output format.")] = Format.TEXT,
    fetch: Annotated[
        bool, typer.Option("--fetch", help="Fetch pinned contract sources from other repositories.")
    ] = False,
    authz_bundle: Annotated[
        list[Path] | None,
        typer.Option(
            "--authz-bundle",
            help="An authztools report bundle (or its report.json) to read instead of running"
            " authztools. Repeatable.",
        ),
    ] = None,
    no_authz: Annotated[
        bool, typer.Option("--no-authz", help="Do not run authztools; report ACC100.")
    ] = False,
) -> None:
    """Validate schemas, references, policy, and neutrality. Works offline."""
    from dpspec.rules.access_authz import AuthzOptions

    if not root.is_dir():
        raise _fail(f"{root} is not a directory")
    if no_authz and authz_bundle:
        raise _fail("--no-authz and --authz-bundle cannot be combined")
    if no_authz:
        authz = AuthzOptions("skipped")
    elif authz_bundle:
        authz = AuthzOptions("bundle", tuple(authz_bundle))
    else:
        authz = AuthzOptions("auto")
    try:
        result = run_lint(root, fetch_refs=fetch, authz=authz)
    except Exception as error:  # report tool failures as exit 2, never as findings
        raise _fail(f"internal error: {error}") from error
    failed = result.failed()
    if output is Format.JSON:
        text = to_json("lint", result.findings, result.suppressed, result.config.fail_on, failed)
    elif output is Format.GITHUB:
        prefix = _annotation_prefix(root)
        text = to_github(result.findings, prefix)
    else:
        text = to_text(result.findings, len(result.suppressed))
    sys.stdout.write(text)
    raise typer.Exit(EXIT_FINDINGS if failed else EXIT_OK)


DIFF_SECTIONS = (
    ("technical", "Technical changes"),
    ("business", "Business changes"),
    ("consumers", "Affected consumers"),
)


@app.command()
def diff(
    root: Annotated[
        Path, typer.Argument(help="Repository or directory to compare.", file_okay=False)
    ] = Path("."),
    base: Annotated[
        str, typer.Option("--base", "-b", help="Git ref to compare against, e.g. origin/main.")
    ] = "origin/main",
    output: Annotated[Format, typer.Option("--format", "-f", help="Output format.")] = Format.TEXT,
) -> None:
    """Classify contract changes since a git ref as breaking or compatible. Works offline."""
    from dpspec.diff.base import DiffError
    from dpspec.diff.compare import SECTION_OF
    from dpspec.diff.run import diff as run_diff

    if not root.is_dir():
        raise _fail(f"{root} is not a directory")
    try:
        result = run_diff(root, base)
    except DiffError as error:
        raise _fail(str(error)) from error
    except Exception as error:  # report tool failures as exit 2, never as findings
        raise _fail(f"internal error: {error}") from error
    failed = result.failed()
    if output is Format.JSON:
        text = to_json("diff", result.findings, result.suppressed, result.config.fail_on, failed)
    elif output is Format.GITHUB:
        prefix = _annotation_prefix(root)
        text = to_github(result.findings, prefix)
    else:
        sections = [
            (title, [f for f in result.findings if SECTION_OF.get(f.rule_id) == key])
            for key, title in DIFF_SECTIONS
        ]
        other = [f for f in result.findings if f.rule_id not in SECTION_OF]
        if other:
            sections.insert(0, ("Configuration", other))
        header = (
            f"Compared with {result.base} ({result.commit[:12]});"
            f" {len(result.changed)} specification file(s) changed."
        )
        text = to_sections(sections, len(result.suppressed), header)
    sys.stdout.write(text)
    raise typer.Exit(EXIT_FINDINGS if failed else EXIT_OK)


@app.command()
def translate(
    root: Annotated[
        Path, typer.Argument(help="Repository or directory to translate.", file_okay=False)
    ] = Path("."),
    check: Annotated[
        bool,
        typer.Option("--check", help="Write nothing; fail if committed output is out of date."),
    ] = False,
    target: Annotated[
        list[str] | None, typer.Option("--target", "-t", help="Only bindings for this target.")
    ] = None,
    affected_since: Annotated[
        str | None,
        typer.Option(
            "--affected-since",
            help="Only products changed since this git ref, and the products that consume them.",
        ),
    ] = None,
    output: Annotated[Format, typer.Option("--format", "-f", help="Output format.")] = Format.TEXT,
) -> None:
    """Generate platform definitions from each product and binding."""
    from dpspec.diff.base import DiffError
    from dpspec.translate.registry import TranslatorError
    from dpspec.translate.run import translate as run_translate

    if not root.is_dir():
        raise _fail(f"{root} is not a directory")
    try:
        result = run_translate(
            root,
            check=check,
            targets=set(target) if target else None,
            affected_since=affected_since,
        )
    except (TranslatorError, DiffError) as error:
        raise _fail(str(error)) from error
    except Exception as error:  # report tool failures as exit 2, never as findings
        raise _fail(f"internal error: {error}") from error
    _report_selection(affected_since, result.products)
    failed = result.failed()
    command = "translate --check" if check else "translate"
    if output is Format.JSON:
        text = to_json(command, result.findings, result.suppressed, result.config.fail_on, failed)
    elif output is Format.GITHUB:
        prefix = _annotation_prefix(root)
        text = to_github(result.findings, prefix)
    else:
        text = to_text(result.findings, len(result.suppressed))
        if check:
            text = f"Checked {len(result.outputs)} output directory(ies).\n" + text
        elif result.written or result.removed:
            text = (
                "".join(f"wrote {d}\n" for d in result.written)
                + "".join(f"removed {d}\n" for d in result.removed)
                + text
            )
        elif result.outputs:
            text = "Nothing written because of errors.\n" + text
    sys.stdout.write(text)
    raise typer.Exit(EXIT_FINDINGS if failed else EXIT_OK)


@app.command()
def targets(
    root: Annotated[
        Path, typer.Argument(help="Repository whose dpspec.yaml holds the allow list.")
    ] = Path("."),
) -> None:
    """List installed translators, whether they are allowed, and their features."""
    from dpspec.config import load_config
    from dpspec.translate.registry import TranslatorError, installed, load

    config, _ = load_config(root) if root.is_dir() else (None, [])
    allow = config.translators if config else None
    found = installed(allow)
    if not found:
        typer.echo("No translators installed.")
        return
    try:
        loaded = load(allow)
    except TranslatorError as error:
        raise _fail(str(error)) from error
    for item in found:
        translator = loaded.get(item.name) if item.allowed else None
        version = translator.version if translator else item.version or "?"
        state = "allowed" if item.allowed else "not allowed (add it to translators.allow)"
        typer.echo(f"{item.name} {version}\t{item.distribution or '?'}\t{state}")
        for feature in translator.features if translator else ():
            typer.echo(f"  {feature.category.value:<15} {feature.name}: {feature.description}")


@app.command(name="test")
def test_command(
    root: Annotated[
        Path, typer.Argument(help="Repository or directory to test.", file_okay=False)
    ] = Path("."),
    level: Annotated[
        str, typer.Option("--level", "-l", help="fixture, translation, or live.")
    ] = "fixture",
    affected_since: Annotated[
        str | None,
        typer.Option(
            "--affected-since",
            help="Only products changed since this git ref, and the products that consume them.",
        ),
    ] = None,
    output: Annotated[Format, typer.Option("--format", "-f", help="Output format.")] = Format.TEXT,
) -> None:
    """Run contract quality rules on fixtures, or check translator output."""
    from dpspec.diff.base import DiffError
    from dpspec.testing.fixture import TestToolMissing
    from dpspec.testing.run import Level, run_tests

    if not root.is_dir():
        raise _fail(f"{root} is not a directory")
    try:
        chosen = Level(level)
    except ValueError as error:
        raise _fail(f"unknown level {level!r}; use fixture, translation, or live") from error
    try:
        result = run_tests(root, chosen, affected_since=affected_since)
    except (TestToolMissing, NotImplementedError, DiffError) as error:
        raise _fail(str(error)) from error
    except Exception as error:  # report tool failures as exit 2, never as findings
        raise _fail(f"internal error: {error}") from error
    _report_selection(affected_since, result.products)
    failed = result.failed()
    if output is Format.JSON:
        text = to_json(
            f"test --level {chosen.value}",
            result.findings,
            result.suppressed,
            result.config.fail_on,
            failed,
        )
    elif output is Format.GITHUB:
        prefix = _annotation_prefix(root)
        text = to_github(result.findings, prefix)
    else:
        text = f"Tested {result.ran} item(s) at the {chosen.value} level.\n" + to_text(
            result.findings, len(result.suppressed)
        )
    sys.stdout.write(text)
    raise typer.Exit(EXIT_FINDINGS if failed else EXIT_OK)
