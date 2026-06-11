#!/usr/bin/env python3
"""
Generate apps/web/src/lib/contracts.ts from apps/api/app/core/contracts.py.
GIT-ADR-016: contracts.py is the single source of truth.

Usage:
    python scripts/gen_contracts.py [--out PATH]
    python scripts/gen_contracts.py | diff - apps/web/src/lib/contracts.ts
"""
from __future__ import annotations

import argparse
import inspect
import sys
import types
import typing
from enum import Enum
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "apps" / "api"))

from pydantic import BaseModel  # noqa: E402

import app.core.contracts as _C  # noqa: E402

# ---------------------------------------------------------------------------
# Type conversion: Python annotation → TypeScript fragment
# ---------------------------------------------------------------------------

_PRIMITIVES: dict[type, str] = {
    str: "string",
    int: "number",
    float: "number",
    bool: "boolean",
}


def _ts(ann: object) -> str:  # noqa: C901 — intentionally broad switch
    if ann is type(None):
        return "null"
    if ann in _PRIMITIVES:
        return _PRIMITIVES[ann]  # type: ignore[index]

    origin = typing.get_origin(ann)
    args = typing.get_args(ann)

    # Literal["a", "b"] → "a" | "b"
    if origin is typing.Literal:
        return " | ".join(f'"{a}"' for a in args)

    # Union (both old-style Optional[X] and new-style X | Y)
    if origin is typing.Union or (
        hasattr(types, "UnionType") and isinstance(ann, types.UnionType)
    ):
        parts = [_ts(a) for a in args]
        return " | ".join(parts)

    # list[X] → X[]
    if origin is list:
        inner = _ts(args[0]) if args else "unknown"
        return f"{inner}[]"

    # dict[K, V] → Record<string, unknown>
    if origin is dict:
        return "Record<string, unknown>"

    # Named class (Enum or BaseModel) → reference by TS name
    if inspect.isclass(ann):
        return ann.__name__

    return "unknown"


def _camel(name: str) -> str:
    parts = name.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


# ---------------------------------------------------------------------------
# Emitters
# ---------------------------------------------------------------------------

def _emit_type_alias(name: str, val: object) -> list[str]:
    """Module-level TypeAlias → export type Name = ...;"""
    if val is str:
        ts_val = "string"
    elif val is int or val is float:
        ts_val = "number"
    elif val is bool:
        ts_val = "boolean"
    elif typing.get_origin(val) is typing.Literal:
        args = typing.get_args(val)
        ts_val = " | ".join(f'"{a}"' for a in args)
    else:
        ts_val = "unknown"
    return [f"export type {name} = {ts_val};", ""]


def _emit_enum(name: str, cls: type) -> list[str]:
    """str(Enum) → export type X = "a" | "b";"""
    values = " | ".join(f'"{m.value}"' for m in cls)
    return [f"export type {name} = {values};", ""]


def _emit_model(name: str, cls: type) -> list[str]:
    """BaseModel → export type X = { field: Type; ... };"""
    lines: list[str] = [f"export type {name} = {{"]

    for field_name, field_info in cls.model_fields.items():
        ts_name = _camel(field_name)
        ts_type = _ts(field_info.annotation)
        # Mark optional only when the field is nullable (default=None or type includes null).
        # Fields with default_factory (e.g. list=[]) are always present in the response —
        # don't mark them optional or callers need spurious optional-chaining.
        has_null_type = "null" in ts_type
        has_none_default = (
            field_info.default is None and field_info.default_factory is None
        )
        optional = has_null_type or has_none_default
        if optional:
            lines.append(f"  {ts_name}?: {ts_type};")
        else:
            lines.append(f"  {ts_name}: {ts_type};")

    lines.extend(["};", ""])
    return lines


# ---------------------------------------------------------------------------
# Main generation
# ---------------------------------------------------------------------------

_HEADER = """\
// AUTO-GENERATED — do not edit by hand.
// Source: apps/api/app/core/contracts.py  (GIT-ADR-016)
// Regenerate: make contracts
"""

# Request body types use the FastAPI wire format (snake_case) — not generated from contracts.py.
# The API endpoint reads source_url directly from the JSON body.
_REQUEST_FOOTER = """
// ---------------------------------------------------------------------------
// Request/response types (ADR-009 ingest — wire format mirrors FastAPI body)
// ---------------------------------------------------------------------------

export type IngestRequest = {
  source_url: string;
};

export type IngestResponse = {
  repoId: ID;
  status: IndexStatus;
};
"""


def generate() -> str:
    output: list[str] = [_HEADER]

    module_name = _C.__name__  # "app.core.contracts"
    module_annotations: dict[str, object] = getattr(_C, "__annotations__", {})

    for attr_name, val in vars(_C).items():
        if attr_name.startswith("_"):
            continue

        # Module-level TypeAlias (ID, SummarySource, …)
        if attr_name in module_annotations:
            output.extend(_emit_type_alias(attr_name, val))
            continue

        # Only process classes defined in THIS module (not imported)
        if not inspect.isclass(val):
            continue
        if getattr(val, "__module__", None) != module_name:
            continue

        if issubclass(val, Enum):
            output.extend(_emit_enum(attr_name, val))
        elif issubclass(val, BaseModel):
            output.extend(_emit_model(attr_name, val))

    output.append(_REQUEST_FOOTER)
    return "\n".join(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="Write output to file (default: stdout)")
    args = parser.parse_args()

    result = generate()

    if args.out:
        Path(args.out).write_text(result, encoding="utf-8")
        print(f"Written to {args.out}", file=sys.stderr)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
