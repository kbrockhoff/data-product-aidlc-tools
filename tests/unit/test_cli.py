from __future__ import annotations

from dpspec.cli import app
from typer.testing import CliRunner

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.startswith("dpspec ")


def test_standards_lists_pinned_versions() -> None:
    result = runner.invoke(app, ["standards"])
    assert result.exit_code == 0
    for expected in ("ODPI ODPS 4.2", "Bitol ODPS 1.1.0", "ODCS 3.2.0"):
        assert expected in result.stdout
