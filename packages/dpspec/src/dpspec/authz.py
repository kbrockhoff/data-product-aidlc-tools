"""Read authztools projects (authorization-sdlc-tools), research R4.

An access policy component references fine-grained policies by the path of an
``authztools.yaml``. dpspec never validates policy contents (FR-025); that is
``authztools report``. It reads only what it needs to stay consistent with
them:

- the targets, because a ``lakeformation`` target means authztools owns the
  LF-Tags, tag assignments, and grants of the product's tables (decision D4),
  so the aws-lakehouse translator must not write LF-tags for them;
- for that target, the rank tags (a resource attribute with named values) and
  the entity snapshot, so lint can check that the snapshot classifies every
  contract table and column as the contract does.

Paths in ``authztools.yaml`` are relative to it, as in authztools.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

Json = Any

LAKEFORMATION = "lakeformation"


class AuthzError(ValueError):
    """An authztools project dpspec cannot read."""


def _dict(value: Json) -> dict[str, Json]:
    return cast(dict[str, Json], value) if isinstance(value, dict) else {}


def _list(value: Json) -> list[Json]:
    return cast(list[Json], value) if isinstance(value, list) else []


def _yaml(path: Path) -> dict[str, Json]:
    try:
        loader: Json = YAML(typ="safe", pure=True)
        data = loader.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError) as error:
        raise AuthzError(f"cannot read {path.name}: {error}") from error
    if not isinstance(data, dict):
        raise AuthzError(f"{path.name} is not a mapping")
    return cast(dict[str, Json], data)


@dataclass(frozen=True)
class Target:
    id: str
    kind: str
    config: Path | None


@dataclass(frozen=True)
class Project:
    path: Path  # the authztools.yaml
    entities: Path | None
    targets: tuple[Target, ...]
    schema: Path | None = None
    policies: Path | None = None
    invariants: Path | None = None

    def lakeformation(self) -> Target | None:
        """The first Lake Formation target by id, or None."""
        return next((t for t in self.targets if t.kind == LAKEFORMATION), None)

    def envelopes(self) -> tuple[Path, ...]:
        """The envelope policy files the invariants name, relative to the invariants file."""
        if self.invariants is None:
            return ()
        try:
            data = _yaml(self.invariants)
        except AuthzError:
            return ()
        found: list[Path] = []
        for invariant in _list(data.get("invariants")):
            for check in _list(_dict(invariant).get("checks")):
                envelope = _dict(check).get("envelope")
                if isinstance(envelope, str):
                    found.append(self.invariants.parent / envelope)
        return tuple(dict.fromkeys(found))

    def inputs(self) -> tuple[Path, ...]:
        """Every file of the project that authztools reads, as far as dpspec knows them."""
        named = [self.schema, self.policies, self.entities, self.invariants]
        named += [t.config for t in self.targets]
        files = [p for p in named if p is not None]
        return tuple(dict.fromkeys([*files, *self.envelopes()]))


def load_project(path: Path) -> Project:
    """The targets and entity snapshot an ``authztools.yaml`` names."""
    data = _yaml(path)
    base = path.parent
    entities, schema, policies, invariants = (
        data.get(k) for k in ("entities", "schema", "policies", "invariants")
    )
    targets: list[Target] = []
    # str keys: an unquoted numeric target id must not break the sort
    for target_id, raw in sorted(_dict(data.get("targets")).items(), key=lambda i: str(i[0])):
        spec = _dict(raw)
        kind, config = spec.get("kind"), spec.get("config")
        if not isinstance(kind, str):
            raise AuthzError(f"target {target_id} has no kind")
        targets.append(
            Target(str(target_id), kind, base / config if isinstance(config, str) else None)
        )
    return Project(
        path,
        base / entities if isinstance(entities, str) else None,
        tuple(targets),
        base / schema if isinstance(schema, str) else None,
        base / policies if isinstance(policies, str) else None,
        base / invariants if isinstance(invariants, str) else None,
    )


@dataclass(frozen=True)
class RankTag:
    """An LF-Tag carrying a ranked resource attribute: tag value -> rank."""

    key: str
    level: str  # database | table | column
    attribute: str
    values: dict[str, int]

    def rank(self, name: str) -> int | None:
        return self.values.get(name)

    def name(self, rank: object) -> str | None:
        return next((n for n, r in self.values.items() if r == rank), None)


@dataclass(frozen=True)
class LakeFormation:
    target: str
    table_type: str
    column_type: str
    tags: tuple[RankTag, ...]
    principal_type: str = "User"
    permissions: tuple[str, ...] = ()  # source actions mapped to LF permissions

    def rank_tag(self, level: str) -> RankTag | None:
        return next((t for t in self.tags if t.level == level), None)


def load_lakeformation(target: Target) -> LakeFormation:
    """The entity types and rank tags of a Lake Formation target config."""
    if target.config is None:
        raise AuthzError(f"target {target.id} has no config")
    data = _yaml(target.config)
    types = {"table": "Table", "column": "Column"} | {
        str(k): str(v) for k, v in _dict(data.get("entity_types")).items()
    }
    tags: list[RankTag] = []
    for key, raw in _dict(data.get("tags")).items():
        spec = _dict(raw)
        values = _dict(spec.get("values"))
        attribute = spec.get("attribute")
        ranks = {
            str(k): v for k, v in values.items() if isinstance(v, int) and not isinstance(v, bool)
        }
        if isinstance(attribute, str) and ranks and len(ranks) == len(values):
            tags.append(RankTag(str(key), str(spec.get("level")), attribute, ranks))
    principal = data.get("principal_type")
    return LakeFormation(
        target.id,
        types["table"],
        types["column"],
        tuple(tags),
        principal if isinstance(principal, str) else "User",
        tuple(sorted(str(k) for k in _dict(data.get("permissions")))),
    )


def load_entities(project: Project) -> dict[tuple[str, str], dict[str, Json]]:
    """(entity type, id) -> attributes, from the Cedar entities JSON."""
    if project.entities is None:
        raise AuthzError(f"{project.path.name} names no entities")
    try:
        data = json.loads(project.entities.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AuthzError(f"cannot read {project.entities.name}: {error}") from error
    found: dict[tuple[str, str], dict[str, Json]] = {}
    for raw in cast(list[Json], data) if isinstance(data, list) else []:
        uid = _dict(_dict(raw).get("uid"))
        etype, eid = uid.get("type"), uid.get("id")
        if isinstance(etype, str) and isinstance(eid, str):
            found[(etype, eid)] = _dict(_dict(raw).get("attrs"))
    return found


__all__ = [
    "LAKEFORMATION",
    "AuthzError",
    "LakeFormation",
    "Project",
    "RankTag",
    "Target",
    "load_entities",
    "load_lakeformation",
    "load_project",
]
