from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_vendored_files_match_manifest() -> None:
    spec = importlib.util.spec_from_file_location(
        "vendor_schemas", ROOT / "tools/vendor_schemas.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["vendor_schemas"] = module
    spec.loader.exec_module(module)
    assert module.main([]) == 0
