"""
Scheme-level and AMC-level AUM.

AMFI publishes:
  - quarterly AAUM per AMC  (reliable, small, easy)
  - monthly/quarterly AAUM per scheme (an XLSX behind a JS-rendered page)

The AMFI site is a Next.js app, so the download links are not in the served
HTML. Rather than pretend to scrape it, this module takes two paths:

  ``load_csv``  - read a checked-in / hand-downloaded CSV. Always works.
  ``fetch_xlsx`` - attempt the direct file URL if you know it.

The seed CSVs in data/seed are real AMFI figures so the tracker builds and
renders offline on a fresh clone. Refreshing them is a documented manual
step until someone contributes a working fetcher.
"""

from __future__ import annotations

import csv
from pathlib import Path


def load_amc_aum(path: Path) -> dict[str, float]:
    """CSV: amc,aum_cr,quarter -> {amc: aum_cr}."""
    out: dict[str, float] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                out[row["amc"].strip()] = float(row["aum_cr"])
            except (KeyError, ValueError):
                continue
    return out


def load_scheme_aum(path: Path) -> dict[int, float]:
    """CSV: scheme_code,aum_cr -> {scheme_code: aum_cr}."""
    out: dict[int, float] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                out[int(row["scheme_code"])] = float(row["aum_cr"])
            except (KeyError, ValueError, TypeError):
                continue
    return out
