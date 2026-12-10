"""Load the specification as it was at a git base ref (plan: Diff).

The base version of each specification file is read with ``git show`` from the
object database, so nothing is checked out and the working tree is untouched.
The files are written to a temporary directory and loaded with the same loader
and resolver as lint, so both sides of a diff are built the same way.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from dpspec.findings import Finding
from dpspec.model.loader import BITOL_FILE, ODPI_FILE
from dpspec.model.resolve import Model, load_model

# Files the loader reads, relative to a product directory.
PRODUCT_FILES = (ODPI_FILE, BITOL_FILE)
NESTED_PATTERNS = ("contracts/*.odcs.yaml", "components/*.component.yaml", "bindings/*.yaml")


class DiffError(Exception):
    """The base cannot be loaded: not a git repository, or an unknown ref."""


@dataclass
class BaseModel:
    ref: str
    commit: str
    model: Model
    findings: list[Finding]  # loader and resolver findings at the base; informational


def _git(cwd: Path, *args: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, timeout=120
        )
    except FileNotFoundError as error:
        raise DiffError("git is not installed") from error
    except subprocess.CalledProcessError as error:
        message = error.stderr.decode("utf-8", "replace").strip()
        raise DiffError(f"git {args[0]} failed: {message}") from error
    except subprocess.TimeoutExpired as error:
        raise DiffError(f"git {args[0]} timed out") from error
    return result.stdout


def _paths(output: bytes) -> list[str]:
    return sorted(p for p in output.decode("utf-8").split("\0") if p)


def is_spec_file(path: str) -> bool:
    """True when the loader would read ``path`` (relative to the specification root)."""
    pure = PurePosixPath(path)
    if pure.name in PRODUCT_FILES:
        return True
    return any(
        len(pure.parts) >= 2 and fnmatch("/".join(pure.parts[-2:]), pattern)
        for pattern in NESTED_PATTERNS
    )


def _prefix(root: Path) -> tuple[Path, str]:
    """Return the repository top level and ``root`` relative to it, with a trailing slash."""
    if not root.is_dir():
        raise DiffError(f"{root} is not a directory")
    top = Path(_git(root, "rev-parse", "--show-toplevel").decode("utf-8").strip())
    relative = root.resolve().relative_to(top.resolve()).as_posix()
    return top, "" if relative == "." else relative + "/"


def resolve_commit(root: Path, ref: str) -> str:
    if ref.startswith("-"):
        raise DiffError(f"invalid ref {ref!r}")
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").decode().strip()
    except DiffError as error:
        raise DiffError(f"unknown ref {ref!r}") from error


def changed_files(root: Path, ref: str, *, spec_only: bool = True) -> list[str]:
    """Files that differ between ``ref`` and the working tree.

    Paths are relative to ``root``. Untracked files count as added. With
    ``spec_only``, only the files the loader reads are returned.
    """
    top, prefix = _prefix(root)
    commit = resolve_commit(root, ref)
    scope = ["--", prefix or "."]
    tracked = _git(top, "diff", "--name-only", "--no-renames", "-z", commit, *scope)
    untracked = _git(top, "ls-files", "--others", "--exclude-standard", "-z", *scope)
    paths = {p.removeprefix(prefix) for p in _paths(tracked) + _paths(untracked)}
    return sorted(p for p in paths if not spec_only or is_spec_file(p))


def load_base_model(root: Path, ref: str) -> BaseModel:
    """Build the model of the specification under ``root`` as it was at ``ref``."""
    top, prefix = _prefix(root)
    commit = resolve_commit(root, ref)
    listing = _git(top, "ls-tree", "-r", "-z", "--name-only", commit, "--", prefix or ".")
    with tempfile.TemporaryDirectory(prefix="dpspec-base-") as tmp:
        base = Path(tmp)
        for path in _paths(listing):
            relative = path.removeprefix(prefix)
            if not is_spec_file(relative):
                continue
            target = base / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_git(top, "show", f"{commit}:{path}"))
        model, findings = load_model(base)
    # Documents are in memory; point the model at the real root, not the deleted copy.
    model.root = root
    return BaseModel(ref, commit, model, findings)


__all__ = [
    "BaseModel",
    "DiffError",
    "changed_files",
    "is_spec_file",
    "load_base_model",
]
