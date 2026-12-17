"""Bring your own data: the schema contract, a mapping from a hospital's export, and `validate`.

    python -m node.data schema                                   # what the model expects, column by column
    python -m node.data validate export.csv [--mapping map.yaml] [--json]

The schema is the contract every hospital of a network shares: the columns the model's
features are built from (node/trainer.py), each with its unit, the clinical range the
features are scaled from, hard limits that catch a wrong unit, and the allowed codes of the
categorical columns. Its name and hash are part of the model spec (node/qgadmm/model_spec.py),
so two hospitals whose nodes expect different data never mix weights.

A hospital's export rarely uses these column names or codes. A mapping file, written by the
hospital's own data steward, renames columns and recodes values:

    columns:            # schema column: the export's column
      age: AgeYears
      sex: Sex
      target: HeartDisease
    values:             # schema column: {export value: schema code}
      sex: {M: 1, F: 0}

`validate` reads the export, applies the mapping and prints a report that stays on this
computer: rows, rows the node cannot use (a missing or non-numeric value, a code the schema
does not have, a value beyond a hard limit), values outside the usual clinical range, and the
label balance. It exits 0 when the file is usable for training (at least MIN_ROWS usable rows
with both labels), 1 when not, 2 when it cannot be read. The node itself trains on the usable
rows only and logs how many it skipped.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .trainer import BINARY, CATEGORICAL, CONTINUOUS, TARGET

SCHEMA_NAME = "uci-heart-v1"
MIN_ROWS = 20

# unit and hard limits (beyond them a value is a unit or entry error) of each continuous column;
# the clinical range it is scaled from is node/trainer.py CONTINUOUS
UNITS = {
    "age": ("years", (1.0, 120.0)),
    "trestbps": ("mm Hg, resting systolic", (50.0, 260.0)),
    "chol": ("mg/dl, serum cholesterol", (40.0, 800.0)),
    "thalach": ("beats/min, maximum heart rate", (30.0, 250.0)),
    "oldpeak": ("mm, exercise ST depression", (-5.0, 10.0)),
}
DESCRIBE = {
    "sex": "1 = male, 0 = female",
    "fbs": "fasting blood sugar > 120 mg/dl: 1 yes, 0 no",
    "exang": "exercise-induced angina: 1 yes, 0 no",
    "cp": "chest pain: 1 typical angina, 2 atypical, 3 non-anginal, 4 asymptomatic",
    "restecg": "resting ECG: 0 normal, 1 ST-T abnormality, 2 left ventricular hypertrophy",
    TARGET: "label: 1 heart disease, 0 none",
}


@dataclass(frozen=True)
class Column:
    name: str
    kind: str  # continuous | binary | categorical | label
    unit: str = ""
    range: tuple[float, float] | None = None  # the usual clinical range (continuous): outside is a warning
    limits: tuple[float, float] | None = None  # hard limits (continuous): outside is an error
    codes: tuple[int, ...] | None = None  # allowed codes (binary, categorical, label)


def schema() -> tuple[Column, ...]:
    cols = [Column(c, "continuous", UNITS[c][0], CONTINUOUS[c], UNITS[c][1]) for c in CONTINUOUS]
    cols += [Column(c, "binary", DESCRIBE[c], codes=(0, 1)) for c in BINARY]
    cols += [Column(c, "categorical", DESCRIBE[c], codes=tuple(v)) for c, v in CATEGORICAL.items()]
    cols.append(Column(TARGET, "label", DESCRIBE[TARGET], codes=(0, 1)))
    return tuple(cols)


def schema_id() -> str:
    """`name:hash` of the schema: goes into the model spec, so its hash covers the data contract."""
    blob = json.dumps([c.__dict__ for c in schema()], sort_keys=True, separators=(",", ":"), default=list)
    return f"{SCHEMA_NAME}:{hashlib.sha256(blob.encode()).hexdigest()[:16]}"


# -- mapping ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mapping:
    columns: dict[str, str] = field(default_factory=dict)  # schema column -> export column
    values: dict[str, dict[str, str]] = field(default_factory=dict)  # schema column -> {export value: code}

    @classmethod
    def load(cls, path: str | Path | None) -> "Mapping":
        if not path:
            return cls()
        raw = yaml.safe_load(Path(path).read_text()) or {}
        names = {c.name for c in schema()}
        unknown = sorted((set(raw.get("columns") or {}) | set(raw.get("values") or {})) - names)
        if unknown:
            raise ValueError(f"{path}: {unknown} are not schema columns (see `python -m node.data schema`)")
        values = {}
        for col, codes in (raw.get("values") or {}).items():
            values[str(col)] = {}
            for a, b in (codes or {}).items():
                if a is None or isinstance(a, bool):
                    raise ValueError(f"{path}: values for {col}: key {a!r} is not text (YAML reads unquoted "
                                     "Yes/No/on/off as true/false): quote it, e.g. \"Yes\": 1")
                values[str(col)][str(a)] = str(b)
        return cls({str(k): str(v) for k, v in (raw.get("columns") or {}).items()}, values)

    def apply(self, row: dict) -> dict:
        out = {}
        for c in schema():
            v = row.get(self.columns.get(c.name, c.name))
            v = "" if v is None else str(v).strip()
            out[c.name] = self.values.get(c.name, {}).get(v, v)
        return out


def read_rows(path: str | Path, mapping: Mapping | None = None) -> list[dict]:
    """The export's rows, in schema column names (comma- or semicolon-separated CSV)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError(f"{path}: empty file")
    head = text.splitlines()[0]
    rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=";" if head.count(";") > head.count(",") else ","))
    if not rows:
        raise ValueError(f"{path}: no data rows")
    m = mapping or Mapping()
    missing = [m.columns.get(c.name, c.name) for c in schema() if m.columns.get(c.name, c.name) not in rows[0]]
    if missing:
        raise ValueError(f"{path}: no column {missing} (map yours to the schema with --mapping)")
    return [m.apply(r) for r in rows]


# -- checking -----------------------------------------------------------------------------------


def row_problems(row: dict) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """(errors that make the row unusable, warnings) for one row in schema names: (column, kind, detail)."""
    errors, warnings = [], []
    for c in schema():
        v = row.get(c.name, "")
        if v in ("", "?", "NA", "NaN", "nan", "null"):
            errors.append((c.name, "missing", "no value"))
            continue
        try:
            x = float(v)
        except ValueError:
            x = math.nan
        if not math.isfinite(x):
            errors.append((c.name, "not a number", repr(v)))
        elif c.codes is not None and (x != int(x) or int(x) not in c.codes):
            errors.append((c.name, "unknown code", f"{v} is not one of {list(c.codes)}"))
        elif c.limits and not c.limits[0] <= x <= c.limits[1]:
            errors.append((c.name, "beyond limits", f"{v} is beyond {c.limits[0]:g}..{c.limits[1]:g} {c.unit} "
                                                    "(wrong unit?)"))
        elif c.range and not c.range[0] <= x <= c.range[1]:
            warnings.append((c.name, "outside usual range",
                             f"{v} is outside the usual {c.range[0]:g}..{c.range[1]:g} {c.unit}"))
    return errors, warnings


def usable_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """The rows the node can train on, and how many it skips."""
    keep = [r for r in rows if not row_problems(r)[0]]
    return keep, len(rows) - len(keep)


@dataclass
class Report:
    rows: int = 0
    usable: int = 0
    errors: dict[str, int] = field(default_factory=dict)  # "column: kind" -> rows
    warnings: dict[str, int] = field(default_factory=dict)
    examples: dict[str, str] = field(default_factory=dict)  # "column: kind" -> its first occurrence
    labels: dict[str, int] = field(default_factory=dict)  # among usable rows

    @property
    def ok(self) -> bool:
        return self.usable >= MIN_ROWS and all(self.labels.get(k, 0) > 0 for k in ("0", "1"))

    def text(self) -> str:
        out = [f"schema {schema_id()}", f"{self.rows} rows, {self.usable} usable for training"]
        for title, d in (("rows the node will skip", self.errors), ("values to check", self.warnings)):
            if d:
                out.append(f"{title}:")
                out += [f"  {n:>6}  {k}  (first: {self.examples[k]})" for k, n in sorted(d.items(), key=lambda kv: -kv[1])]
        total = sum(self.labels.values())
        if total:
            out.append("labels among usable rows: " + ", ".join(
                f"{k} = {n} ({n / total:.0%})" for k, n in sorted(self.labels.items())))
        out.append("usable for training" if self.ok else
                   f"NOT usable: needs at least {MIN_ROWS} usable rows and both labels")
        out.append("(this report stays on this computer)")
        return "\n".join(out)


def validate(path: str | Path, mapping: Mapping | None = None) -> Report:
    rows = read_rows(path, mapping)
    rep = Report(rows=len(rows))
    for line, row in enumerate(rows, start=2):  # line 1 is the header
        errors, warnings = row_problems(row)
        for d, items in ((rep.errors, errors), (rep.warnings, warnings)):
            for col, kind, detail in items:
                key = f"{col}: {kind}"
                d[key] = d.get(key, 0) + 1
                rep.examples.setdefault(key, f"line {line}, {detail}")
        if not errors:
            rep.usable += 1
            label = str(int(float(row[TARGET])))
            rep.labels[label] = rep.labels.get(label, 0) + 1
    return rep


# -- command line -------------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m node.data", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("schema", help="print the schema contract")
    v = sub.add_parser("validate", help="check a data export against the schema (local-only report)")
    v.add_argument("file")
    v.add_argument("--mapping", help="YAML mapping from the export's columns and codes to the schema")
    v.add_argument("--json", action="store_true", help="the report as JSON")
    args = ap.parse_args(argv)
    if args.cmd == "schema":
        print(f"schema {schema_id()}")
        for c in schema():
            extra = (f"usual {c.range[0]:g}..{c.range[1]:g}, limits {c.limits[0]:g}..{c.limits[1]:g}" if c.range
                     else f"codes {list(c.codes)}")
            print(f"  {c.name:<9} {c.kind:<12} {c.unit}; {extra}")
        return 0
    try:
        rep = validate(args.file, Mapping.load(args.mapping))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"validate: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({**rep.__dict__, "schema": schema_id(), "ok": rep.ok}, indent=2))
    else:
        print(rep.text())
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
