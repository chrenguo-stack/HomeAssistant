from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_TOOL_PATH = Path(__file__).resolve().parents[4] / "tools" / "n3l_m7a04_acceptance.py"
_SPEC = importlib.util.spec_from_file_location("n3l_m7a04_acceptance", _TOOL_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["n3l_m7a04_acceptance"] = _MOD
_SPEC.loader.exec_module(_MOD)


def test_endurance_accumulator_and_evaluator_pass_on_stable_48h_curve() -> None:
    acc = _MOD.EnduranceAccumulator(expected_period_s=45.0)
    t0 = 1_766_400_000.0
    # Simulate 48h + 15min at 45s intervals with gentle linear discharge 4120 -> 4020 mV.
    total_samples = int((48.25 * 3600) / 45) + 1
    for i in range(total_samples):
        vbat = 4.12 - (0.10 * i / max(1, total_samples - 1))
        acc.add_document(
            {
                "boot_id": "boot_0000000000000001",
                "seq": i + 1,
                "measurements": {"battery_v": round(vbat, 3), "battery_pct": 95},
            },
            received_unix_s=t0 + i * 45.0,
        )
    summary = acc.summary()
    assert summary["boot_id_changes"] == 0
    assert summary["pdr"] == 1.0
    assert summary["vbat_min_mv"] >= 4020
    assert summary["mv_per_24h"] is not None and 45.0 <= summary["mv_per_24h"] <= 55.0

    ok, failures = _MOD.evaluate_endurance_summary(summary)
    assert ok is True
    assert failures == []


def test_endurance_evaluator_fails_closed_on_droop_reboot_or_short_run(tmp_path: Path) -> None:
    acc = _MOD.EnduranceAccumulator(expected_period_s=45.0)
    t0 = 1_766_400_000.0
    acc.add_document(
        {"boot_id": "boot_1", "seq": 1, "measurements": {"battery_v": 3.85}},
        received_unix_s=t0,
    )
    acc.add_document(
        {"boot_id": "boot_2", "seq": 1, "measurements": {"battery_v": 3.15}},
        received_unix_s=t0 + 600.0,
    )
    summary = acc.summary()
    ok, failures = _MOD.evaluate_endurance_summary(summary)
    assert ok is False
    assert any(f.startswith("duration_below_threshold") for f in failures)
    assert any(f.startswith("unexpected_boot_id_changes") for f in failures)
    assert any(f.startswith("vbat_droop_below_threshold") for f in failures)
    assert any(f.startswith("max_gap_exceeded") for f in failures)

    summary_file = tmp_path / "summary.json"
    summary_file.write_text(json.dumps(summary), encoding="utf-8")
    assert _MOD.main(["evaluate-endurance", str(summary_file)]) == 1
