"""Load YAML into plain Python data while keeping the position of every node."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import MarkedYAMLError
from ruamel.yaml.scalarbool import ScalarBoolean

from dpspec.findings import Location

Json = Any


class YamlLoadError(Exception):
    """The file is not readable, valid YAML, or has duplicate keys."""

    def __init__(self, message: str, line: int | None = None, column: int | None = None):
        super().__init__(message)
        self.line = line
        self.column = column


def escape(token: str | int) -> str:
    """Escape one JSON Pointer reference token (RFC 6901)."""
    return str(token).replace("~", "~0").replace("/", "~1")


def pointer(*tokens: str | int) -> str:
    return "".join("/" + escape(t) for t in tokens)


@dataclass
class YamlDocument:
    """A YAML document as plain data, with 1-based positions by JSON Pointer."""

    path: str  # repository-relative, POSIX separators
    data: Json
    positions: dict[str, tuple[int, int]] = field(default_factory=dict[str, tuple[int, int]])

    def location(self, at: str = "") -> Location:
        """Return the location of ``at``, or of its nearest ancestor with a position."""
        probe = at
        while True:
            if probe in self.positions:
                line, column = self.positions[probe]
                return Location(self.path, at, line, column)
            if not probe:
                return Location(self.path, at, 1, 1)
            probe = probe.rpartition("/")[0]

    def get(self, at: str) -> Json:
        """Return the value at a JSON Pointer, or None when it does not exist."""
        node: Json = self.data
        if not at:
            return node
        for raw in at.split("/")[1:]:
            token = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and token in node:
                node = cast(dict[str, Json], node)[token]
            elif isinstance(node, list) and token.isdigit():
                items = cast(list[Json], node)
                if int(token) >= len(items):
                    return None
                node = items[int(token)]
            else:
                return None
        return node


def _yaml() -> YAML:
    yaml = YAML(typ="rt", pure=True)
    yaml.allow_duplicate_keys = False
    return yaml


def _mark(error: MarkedYAMLError) -> tuple[int | None, int | None, str]:
    """Extract a 1-based position and message from an untyped ruamel error."""
    err: Any = error
    mark: Any = err.problem_mark or err.context_mark
    line: int | None = int(mark.line) + 1 if mark is not None else None
    column: int | None = int(mark.column) + 1 if mark is not None else None
    problem = str(err.problem or err.context or "invalid YAML")
    return line, column, problem


def _plain(node: Any, at: str, positions: dict[str, tuple[int, int]]) -> Json:
    """Convert ruamel round-trip nodes (untyped) to builtins, recording positions."""
    if isinstance(node, CommentedMap):
        mapping: Any = node
        result: dict[str, Json] = {}
        for key in list(mapping.keys()):
            name = str(key)
            child = at + "/" + escape(name)
            line, column = mapping.lc.key(key)
            positions[child] = (int(line) + 1, int(column) + 1)
            result[name] = _plain(mapping[key], child, positions)
        return result
    if isinstance(node, CommentedSeq):
        sequence: Any = node
        items: list[Json] = []
        for index in range(len(sequence)):
            child = f"{at}/{index}"
            line, column = sequence.lc.item(index)
            positions[child] = (int(line) + 1, int(column) + 1)
            items.append(_plain(sequence[index], child, positions))
        return items
    if isinstance(node, dt.datetime | dt.date):
        # JSON Schema sees YAML timestamps as the strings they were written as.
        return node.isoformat()
    # ruamel returns subclasses (ScalarBoolean is an int); convert to builtins.
    if isinstance(node, bool | ScalarBoolean):
        return bool(node)
    if isinstance(node, str):
        return str(node)
    if isinstance(node, int):
        return int(node)
    if isinstance(node, float):
        return float(node)
    return node


def load_yaml(file: Path, relative: str) -> YamlDocument:
    """Load one YAML file. Raise YamlLoadError with a position on failure."""
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise YamlLoadError(f"cannot read file: {error}") from error
    loader: Any = _yaml()
    try:
        raw: Any = loader.load(text)
    except MarkedYAMLError as error:
        line, column, problem = _mark(error)
        raise YamlLoadError(f"invalid YAML: {problem}", line, column) from error
    except Exception as error:  # ruamel raises several unrelated types for bad input
        raise YamlLoadError(f"invalid YAML: {error}") from error
    positions: dict[str, tuple[int, int]] = {"": (1, 1)}
    return YamlDocument(relative, _plain(raw, "", positions), positions)
