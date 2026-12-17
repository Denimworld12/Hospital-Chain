#!/usr/bin/env python3
"""Download the Framingham teaching extract used by experiments/cardio_peer_benchmark.py.

4,240 rows, 16 columns, target `TenYearCHD` (10-year incident coronary heart
disease). The file is NOT committed: its redistribution licence is unknown (see
data/README.md), so this script fetches it on demand from the mirror the
benchmark cites, checks the upstream bytes against a pinned SHA-256, and writes
a normalised copy:

    * old-Mac `\\r` line endings become `\\n`
    * the literal `NA` (missing value) becomes an empty field

Stdlib only; an existing output file is left alone unless --force is given.

    python3 data/prepare_framingham.py           # -> data/cardio/framingham_cardiovascular.csv
    python3 data/prepare_framingham.py --out /some/file.csv

Source: https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv
(Duke STA 210 course repository; no licence). The columns match the first exam
of the NHLBI BioLINCC Framingham teaching dataset, whose documentation says
teaching datasets are not suitable for publication.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/sta210-sp20/datasets/master/framingham.csv"
SHA256 = "2c0e57dc0361b420becf1facec0a054af06c420eae0ae2faf0fdc8591fadb018"
OUT = Path(__file__).resolve().parent / "cardio" / "framingham_cardiovascular.csv"
HEADERS = {"User-Agent": "medchain-prepare-framingham/1.0"}
HEADER = (
    "male,age,education,currentSmoker,cigsPerDay,BPMeds,prevalentStroke,prevalentHyp,"
    "diabetes,totChol,sysBP,diaBP,BMI,heartRate,glucose,TenYearCHD"
)


def fetch(url: str = URL, timeout: float = 60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as resp:
        return resp.read()


def normalise(raw: bytes) -> str:
    """Verify the upstream bytes and return the CSV with `\\n` line endings and blanks for `NA`."""
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SHA256:
        raise ValueError(f"upstream SHA-256 is {digest}, expected {SHA256}; refusing to use a changed file")
    text = raw.decode("ascii")
    lines = [line for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line]
    if lines[0] != HEADER:
        raise ValueError(f"unexpected header: {lines[0]!r}")
    rows = [",".join("" if field == "NA" else field for field in line.split(",")) for line in lines]
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--force", action="store_true", help="download again even if the output file exists")
    args = ap.parse_args(argv)
    if args.out.is_file() and not args.force:
        print(f"{args.out} already exists (use --force to download again)")
        return 0
    text = normalise(fetch())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="ascii", newline="\n")
    print(f"{text.count(chr(10)) - 1} rows written to {args.out} (upstream SHA-256 verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
