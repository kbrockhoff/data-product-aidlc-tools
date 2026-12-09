"""Shared fixtures: a local producer repository for pinned git references."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "PATH": os.environ.get("PATH", ""),
}


def git(*args: str, cwd: Path) -> str:
    """Run git isolated from the user's configuration (signing, hooks, identity)."""
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=GIT_ENV
    ).stdout.strip()


@pytest.fixture
def producer(tmp_path: Path) -> Path:
    """A local producer repository with a tag, a branch, and a contract."""
    work = tmp_path / "producer"
    (work / "contracts").mkdir(parents=True)
    shutil.copy(
        EXAMPLES / "master-data/contracts/customer-360.odcs.yaml",
        work / "contracts/customer-360.odcs.yaml",
    )
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "contract", cwd=work)
    git("tag", "v3.0.0", cwd=work)
    git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=work)
    return work
