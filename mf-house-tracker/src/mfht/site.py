"""Emit the JSON bundle the static site reads. No server, no database."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def write_bundle(
    out_dir: Path,
    positions: list,
    house_rows: list[dict],
    league: dict[str, list[dict]],
    cat_totals: list[dict],
    amc_aum: dict[str, float],
    coverage: dict,
    adapter_reports: list[dict],
    as_of: str,
    demo: bool = False,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    bundle = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": as_of,
        "demo": demo,
        "meta": {
            "cap_pct": 10.0,
            "regulation": (
                "SEBI (Mutual Funds) Regulations, Seventh Schedule - a mutual "
                "fund under all its schemes shall not own more than 10% of any "
                "company's paid-up capital carrying voting rights."
            ),
            "bands": {"BREACH": 10.0, "CRITICAL": 9.0, "WARNING": 8.0, "WATCH": 7.0},
        },
        "amc_aum": [{"amc": k, "aum_cr": v} for k, v in
                    sorted(amc_aum.items(), key=lambda kv: -kv[1])],
        "houses": house_rows,
        "positions": [p.to_dict() if hasattr(p, "to_dict") else p for p in positions],
        "categories": cat_totals,
        "league": league,
        "data_quality": {"reference_coverage": coverage, "adapters": adapter_reports},
    }
    path = out_dir / "data.json"
    path.write_text(json.dumps(bundle, separators=(",", ":")))
    return path
