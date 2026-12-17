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

`validate` reads the export, applies the mapping and prints a report: rows, rows the node
cannot use (a missing or non-numeric value, a code the schema does not have, a value beyond a
hard limit), values outside the usual clinical range, and the label balance. It names columns,
line numbers, reasons and counts, never a cell's value, so it can be pasted into a support
ticket. It exits 0 when the file is usable for training (at least MIN_ROWS usable rows and
MIN_PER_LABEL of each label), 1 when not, 2 when it cannot be read. The node applies the same
check (`check`) at startup: it trains on the usable rows only, and does not start on a file
`validate` calls not usable.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .trainer import BINARY, CATEGORICAL, CONTINUOUS, TARGET

SCHEMA_NAME = "uci-heart-v1"
MIN_ROWS = 20
MIN_PER_LABEL = 2  # the node holds out a stratified test split: it needs two rows of each label
IMBALANCE_SHARE, IMBALANCE_ROWS = 0.10, 5  # a label rarer than this is flagged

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
        raw = yaml.safe_load(Path(path).read_text())
        if raw is None:
            return cls()
        if not isinstance(raw, dict) or set(raw) - {"columns", "values"}:
            raise ValueError(f"{path}: a mapping file holds only `columns:` and `values:` blocks")
        cols, vals = raw.get("columns") or {}, raw.get("values") or {}
        if not isinstance(cols, dict) or not isinstance(vals, dict):
            raise ValueError(f"{path}: `columns:` and `values:` must each map schema columns to something")
        names = {c.name for c in schema()}
        unknown = sorted(str(k) for k in (set(cols) | set(vals)) - names)
        if unknown:
            raise ValueError(f"{path}: {unknown} are not schema columns (see `python -m node.data schema`)")
        columns = {}
        for col, src in cols.items():
            if not isinstance(src, (str, int)) or isinstance(src, bool):
                raise ValueError(f"{path}: columns: {col} must name one column of the export (quote it if needed)")
            columns[col] = str(src)
        values = {}
        for col, codes in vals.items():
            if codes is None:
                continue
            if not isinstance(codes, dict):
                raise ValueError(f"{path}: values: {col} must map export values to schema codes")
            values[col] = {}
            for a, b in codes.items():
                for side in (a, b):
                    if side is None or isinstance(side, bool) or not isinstance(side, (str, int, float)):
                        raise ValueError(f"{path}: values: {col}: an entry is not plain text or a number (YAML "
                                         "reads unquoted Yes/No/on/off/null as true/false/empty): quote it, "
                                         "e.g. \"Yes\": 1")
                values[col][str(a)] = str(b)
        return cls(columns, values)

    def source(self, name: str) -> str:
        return self.columns.get(name, name)

    def apply(self, row: dict, decimal_comma: bool = False) -> dict:
        out = {}
        for c in schema():
            v = row.get(c.name)
            v = "" if v is None else str(v).strip()
            v = self.values.get(c.name, {}).get(v, v)
            if decimal_comma and re.fullmatch(r"[+-]?\d+,\d+", v):
                v = v.replace(",", ".")
            out[c.name] = v
        return out


def _key(name: str) -> str:
    return name.strip().casefold()


def read_rows(path: str | Path, mapping: Mapping | None = None) -> list[dict]:
    """The export's rows, in schema column names. Comma-, semicolon- or tab-separated (a semicolon file may use
    decimal commas), UTF-8 or Windows-1252; header names are matched ignoring case and surrounding spaces.
    Error messages name the file, the column names the schema or mapping expects, column positions, line
    numbers and counts, never text read from the file: line 1 may be a patient when the export has no header row."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1252")
        except UnicodeDecodeError:
            raise ValueError(f"{path}: not UTF-8 or Windows-1252 text") from None
    if not text.strip():
        raise ValueError(f"{path}: empty file")
    head = text.splitlines()[0]
    delim = max((",", ";", "\t"), key=head.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    try:
        header = next(reader)
        body = list(reader)
    except csv.Error:  # e.g. a field over the csv module's size limit; its message is replaced, not echoed
        raise ValueError(f"{path}: cannot be read as CSV near line {reader.line_num}") from None
    keys = [_key(h) for h in header]
    m = mapping or Mapping()
    expected = [_key(m.source(c.name)) for c in schema()]
    if not set(expected) & set(keys):
        raise ValueError(f"{path}: line 1 has none of the schema's column names: is it a header row? The export "
                         "needs one (`python -m node.data schema` lists the names; --mapping renames yours)")
    dupes = sorted({k for k in keys if keys.count(k) > 1 and k in expected})
    if dupes:  # only names the schema or mapping expects are echoed; others are not relevant to reading the file
        positions = [i + 1 for i, k in enumerate(keys) if k in dupes]
        raise ValueError(f"{path}: the header has the column(s) {dupes} more than once (columns {positions})")
    where = {}
    missing = []
    for c in schema():
        k = _key(m.source(c.name))
        if k in keys:
            where[c.name] = keys.index(k)
        else:
            missing.append(m.source(c.name))
    if missing:
        raise ValueError(f"{path}: no column {missing} (map yours to the schema with --mapping; "
                         "`python -m node.data schema` lists the schema's columns)")
    rows = [r for r in body if any(cell.strip() for cell in r)]
    if not rows:
        raise ValueError(f"{path}: no data rows")
    return [m.apply({n: (r[i] if i < len(r) else "") for n, i in where.items()}, decimal_comma=delim == ";")
            for r in rows]


# -- checking -----------------------------------------------------------------------------------


def row_problems(row: dict) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(errors that make the row unusable, warnings) for one row in schema names, as (column, reason). Reasons are
    fixed phrases built from the schema, never from the cell's value: reports leave the computer in tickets."""
    errors, warnings = [], []
    for c in schema():
        v = row.get(c.name, "")
        if v in ("", "?", "NA", "NaN", "nan", "null"):
            errors.append((c.name, "missing"))
            continue
        try:
            x = float(v)
        except ValueError:
            x = math.nan
        if not math.isfinite(x):
            errors.append((c.name, "not a number"))
        elif c.codes is not None and (x != int(x) or int(x) not in c.codes):
            errors.append((c.name, f"code not in {list(c.codes)}"))
        elif c.limits and x < c.limits[0]:
            errors.append((c.name, f"below hard limit {c.limits[0]:g} {c.unit} (wrong unit?)"))
        elif c.limits and x > c.limits[1]:
            errors.append((c.name, f"above hard limit {c.limits[1]:g} {c.unit} (wrong unit?)"))
        elif c.range and x < c.range[0]:
            warnings.append((c.name, f"below usual {c.range[0]:g} {c.unit}"))
        elif c.range and x > c.range[1]:
            warnings.append((c.name, f"above usual {c.range[1]:g} {c.unit}"))
    return errors, warnings


@dataclass
class Report:
    rows: int = 0
    usable: int = 0
    errors: dict[str, int] = field(default_factory=dict)  # "column: reason" -> rows
    warnings: dict[str, int] = field(default_factory=dict)
    examples: dict[str, int] = field(default_factory=dict)  # "column: reason" -> line of its first occurrence
    labels: dict[str, int] = field(default_factory=dict)  # among usable rows

    @property
    def ok(self) -> bool:
        """The one rule for "can this node train": validate's exit code and the node's startup both use it."""
        return self.usable >= MIN_ROWS and all(self.labels.get(k, 0) >= MIN_PER_LABEL for k in ("0", "1"))

    @property
    def imbalanced(self) -> bool:
        total = sum(self.labels.values())
        return bool(total) and min(self.labels.get(k, 0) for k in ("0", "1")) < max(IMBALANCE_ROWS,
                                                                                    IMBALANCE_SHARE * total)

    def problem(self) -> str:
        """Why the node cannot train on it, in counts only (empty when it can)."""
        if self.ok:
            return ""
        return (f"{self.usable} usable rows (labels 0: {self.labels.get('0', 0)}, 1: {self.labels.get('1', 0)}); "
                f"the node needs at least {MIN_ROWS} usable rows and {MIN_PER_LABEL} of each label")

    def text(self) -> str:
        out = [f"schema {schema_id()}", f"{self.rows} rows, {self.usable} usable for training"]
        for title, d in (("rows the node will skip", self.errors), ("values to check", self.warnings)):
            if d:
                out.append(f"{title}:")
                out += [f"  {n:>6}  {k}  (first on line {self.examples[k]})"
                        for k, n in sorted(d.items(), key=lambda kv: -kv[1])]
        if any(k.startswith(f"{TARGET}: code") for k in self.errors):
            out.append(f"hint: a UCI-style 0-4 severity label maps to the schema's 0/1 with a mapping such as "
                       f"`values: {{{TARGET}: {{\"2\": 1, \"3\": 1, \"4\": 1}}}}`")
        if any(k.endswith(": not a number") for k in self.errors):
            out.append("hint: text in a numeric column usually means a column is mapped to the wrong export column")
        total = sum(self.labels.values())
        if total:
            out.append("labels among usable rows: " + ", ".join(
                f"{k} = {n} ({n / total:.0%})" for k, n in sorted(self.labels.items())))
        if self.imbalanced:
            out.append(f"warning: one label is rare (under {IMBALANCE_SHARE:.0%} or {IMBALANCE_ROWS} rows): this "
                       "site's own model will mostly predict the common label")
        out.append("usable for training" if self.ok else f"NOT usable: {self.problem()}")
        out.append("(this report names columns, line numbers and counts, never a cell's value)")
        return "\n".join(out)


def check(rows: list[dict]) -> tuple[Report, list[dict]]:
    """The report on rows in schema names, and the rows the node trains on: validate and LocalTrainer both use it."""
    rep = Report(rows=len(rows))
    keep = []
    for line, row in enumerate(rows, start=2):  # line 1 is the header
        errors, warnings = row_problems(row)
        for d, items in ((rep.errors, errors), (rep.warnings, warnings)):
            for col, reason in items:
                key = f"{col}: {reason}"
                d[key] = d.get(key, 0) + 1
                rep.examples.setdefault(key, line)
        if not errors:
            keep.append(row)
            label = str(int(float(row[TARGET])))
            rep.labels[label] = rep.labels.get(label, 0) + 1
    rep.usable = len(keep)
    return rep, keep


def usable_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """The rows the node can train on, and how many it skips."""
    _, keep = check(rows)
    return keep, len(rows) - len(keep)


def validate(path: str | Path, mapping: Mapping | None = None) -> Report:
    return check(read_rows(path, mapping))[0]


class DataNotUsable(ValueError):
    """The node's data fails the same check `validate` applies: the node does not start on it."""


def training_rows(path: str | Path, mapping: str | Path | None = None) -> tuple[list[dict], Report]:
    """The rows a node trains on, or DataNotUsable naming only counts."""
    rep, keep = check(read_rows(path, Mapping.load(mapping)))
    if not rep.ok:
        raise DataNotUsable(f"{path}: {rep.problem()}. Run `python -m node.data validate` on it")
    return keep, rep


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
