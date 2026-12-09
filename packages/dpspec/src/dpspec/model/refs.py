"""Pinned git references to contracts in other product repositories (spec FR-022).

A reference has the form ``git+<transport>://<repository>@<tag-or-commit>#<path>``,
for example
``git+https://github.com/example/orders@v2.1.0#contracts/order-records.odcs.yaml``.

``fetch`` is the only function that uses the network. It records whether the
ref is a tag or a commit, and refuses branches. Lint reads the cache only, so
it stays offline once references have been fetched.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

TRANSPORTS = ("https", "ssh", "file")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
REF_NAME = re.compile(r"^[A-Za-z0-9._/+-]+$")


class GitRefError(ValueError):
    """A reference is malformed, unpinned, or cannot be fetched."""


@dataclass(frozen=True)
class GitRef:
    repository: str  # transport URL without the git+ prefix
    ref: str  # tag name or 40-character commit
    path: str  # file path inside the repository

    @property
    def text(self) -> str:
        return f"git+{self.repository}@{self.ref}#{self.path}"


def is_git_ref(value: str) -> bool:
    return value.startswith("git+")


def parse_git_ref(value: str) -> GitRef:
    """Parse a reference. Raise GitRefError when it is malformed."""
    if not is_git_ref(value):
        raise GitRefError(f"not a git reference: {value!r}")
    body = value[len("git+") :]
    transport = body.partition("://")[0]
    if transport not in TRANSPORTS:
        raise GitRefError(f"unsupported transport {transport!r} in {value!r}")
    left, hash_, path = body.partition("#")
    repository, at, ref = left.rpartition("@")
    if not hash_ or not path:
        raise GitRefError(f"missing '#<path>' in {value!r}")
    if not at or "://" not in repository or not ref:
        raise GitRefError(f"missing '@<tag-or-commit>' in {value!r}")
    if not REF_NAME.match(ref) or ".." in ref:
        raise GitRefError(f"invalid ref {ref!r} in {value!r}")
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        raise GitRefError(f"path must be relative inside the repository: {path!r}")
    return GitRef(repository, ref, str(pure))


def cache_root() -> Path:
    if override := os.environ.get("DPSPEC_CACHE_DIR"):
        return Path(override)
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "dpspec"


def _entry_dir(ref: GitRef, root: Path) -> Path:
    digest = hashlib.sha256(ref.repository.encode()).hexdigest()[:16]
    safe_ref = ref.ref.replace("/", "%2F")
    return root / "repos" / digest / safe_ref


@dataclass(frozen=True)
class CachedRef:
    kind: str  # "tag" or "commit"
    commit: str
    file: Path


def lookup(ref: GitRef, root: Path | None = None) -> CachedRef | None:
    """Return the cached file for ``ref``, or None when it has not been fetched."""
    entry = _entry_dir(ref, root or cache_root())
    try:
        meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if meta.get("repository") != ref.repository or meta.get("kind") not in ("tag", "commit"):
        return None
    return CachedRef(meta["kind"], meta["commit"], entry / "tree" / ref.path)


def _git(*args: str, cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except FileNotFoundError as error:
        raise GitRefError("git is not installed") from error
    except subprocess.CalledProcessError as error:
        raise GitRefError(f"git {args[0]} failed: {error.stderr.strip()}") from error
    except subprocess.TimeoutExpired as error:
        raise GitRefError(f"git {args[0]} timed out") from error
    return result.stdout


def classify(ref: GitRef) -> tuple[str, str]:
    """Return (kind, commit) for a ref, asking the remote. Refuse branches."""
    if COMMIT.match(ref.ref):
        return "commit", ref.ref
    listing = _git("ls-remote", ref.repository)
    tags: dict[str, str] = {}
    branches: set[str] = set()
    for line in listing.splitlines():
        sha, _, name = line.partition("\t")
        if name.startswith("refs/tags/"):
            tag = name[len("refs/tags/") :]
            if tag.endswith("^{}"):
                tags[tag[:-3]] = sha  # peeled commit of an annotated tag
            else:
                tags.setdefault(tag, sha)
        elif name.startswith("refs/heads/"):
            branches.add(name[len("refs/heads/") :])
    if ref.ref in tags:
        return "tag", tags[ref.ref]
    if ref.ref in branches:
        raise GitRefError(
            f"{ref.text} names the branch {ref.ref!r}; pin a tag or a 40-character commit"
        )
    raise GitRefError(f"{ref.ref!r} is not a tag or commit in {ref.repository}")


def fetch(ref: GitRef, root: Path | None = None) -> CachedRef:
    """Fetch ``ref`` into the cache, unless it is there already."""
    root = root or cache_root()
    if (cached := lookup(ref, root)) is not None:
        return cached
    kind, commit = classify(ref)
    entry = _entry_dir(ref, root)
    entry.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=entry.parent) as tmp:
        work = Path(tmp) / "tree"
        work.mkdir()
        _git("init", "-q", cwd=work)
        _git("remote", "add", "origin", ref.repository, cwd=work)
        wanted = f"refs/tags/{ref.ref}" if kind == "tag" else commit
        _git("fetch", "-q", "--depth", "1", "origin", wanted, cwd=work)
        _git("checkout", "-q", "FETCH_HEAD", cwd=work)
        fetched = _git("rev-parse", "HEAD", cwd=work).strip()
        if fetched != commit:
            raise GitRefError(f"{ref.text} resolved to {fetched}, expected {commit}")
        shutil.rmtree(work / ".git")
        meta = {"repository": ref.repository, "ref": ref.ref, "kind": kind, "commit": commit}
        (Path(tmp) / "meta.json").write_text(json.dumps(meta, sort_keys=True), encoding="utf-8")
        if entry.exists():
            shutil.rmtree(entry)
        Path(tmp).rename(entry)
        Path(tmp).mkdir()  # let TemporaryDirectory clean up the now-empty name
    cached = lookup(ref, root)
    assert cached is not None
    return cached
