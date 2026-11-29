"""Two-group differential abundance (difference of means + label permutations)."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import numpy as np

from .. import __version__
from ..errors import GaxisError
from ..models.analysis import AnalysisRun, DifferentialParams

RECIPE_DIFFERENTIAL = {
    "id": "differential-abundance",
    "title": "Two-group differential abundance",
    "input": "long table: sample,group,feature,abundance",
    "outputs": ["differential.csv"],
    "params": ["group_a", "group_b", "permutations"],
    "engine": "python (numpy)",
    "note": "difference of means with label permutation; no distributional assumption",
}


def _read(path: Path) -> tuple[dict[str, dict[str, list[float]]], list[str]]:
    delimiter = "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        header = reader.fieldnames or []
        required = ["sample", "group", "feature", "abundance"]
        missing = [name for name in required if name not in header]
        if missing:
            raise GaxisError(
                "data_contract_violation",
                f"differential requires {required}; missing {missing}",
                hint=f"available: {header}",
            )
        values: dict[str, dict[str, list[float]]] = {}
        features: list[str] = []
        for row in reader:
            group = (row["group"] or "").strip()
            feature = (row["feature"] or "").strip()
            if not group or not feature:
                continue
            try:
                abundance = float(row["abundance"])
            except ValueError:
                continue
            values.setdefault(feature, {}).setdefault(group, []).append(abundance)
            if feature not in features:
                features.append(feature)
    return values, features


def _bh(p_values: list[float]) -> list[float]:
    n = len(p_values)
    order = sorted(range(n), key=lambda index: p_values[index])
    adjusted = [1.0] * n
    previous = 1.0
    for rank, index in reversed(list(enumerate(order, start=1))):
        value = min(previous, p_values[index] * n / rank)
        adjusted[index] = value
        previous = value
    return adjusted


def run_differential(input_path: Path, *, out_dir: Path, params: DifferentialParams) -> AnalysisRun:
    values, features = _read(input_path)
    if params.group_a == params.group_b:
        raise GaxisError("bad_parameter", "group_a and group_b must differ")
    rng = np.random.default_rng(params.seed)
    rows: list[dict[str, object]] = []
    raw_p: list[float] = []
    for feature in features:
        left = values[feature].get(params.group_a, [])
        right = values[feature].get(params.group_b, [])
        if not left or not right:
            continue
        combined = np.asarray(left + right, dtype=float)
        labels = np.array([0] * len(left) + [1] * len(right))
        difference = float(np.mean(right) - np.mean(left))
        more_extreme = 0
        for _ in range(params.permutations):
            shuffled = rng.permutation(labels)
            permuted = float(combined[shuffled == 1].mean() - combined[shuffled == 0].mean())
            if abs(permuted) >= abs(difference) - 1e-12:
                more_extreme += 1
        p_value = (more_extreme + 1) / (params.permutations + 1)
        raw_p.append(p_value)
        rows.append(
            {
                "feature": feature,
                "mean_a": round(float(np.mean(left)), 8),
                "mean_b": round(float(np.mean(right)), 8),
                "difference": round(difference, 8),
                "p_value": round(p_value, 8),
                "neg_log10_p": round(-float(np.log10(max(p_value, 1e-300))), 8),
            }
        )
    if not rows:
        raise GaxisError("data_contract_violation", "no feature has both requested groups")
    adjusted = _bh(raw_p)
    for row, value in zip(rows, adjusted, strict=True):
        row["p_adjusted"] = round(value, 8)
        row["significant"] = "yes" if value <= params.alpha else "no"

    digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
    run_id = hashlib.sha256(
        f"differential-v1:{digest}:{params.model_dump_json()}".encode()
    ).hexdigest()[:10]
    target = out_dir / run_id
    target.mkdir(parents=True, exist_ok=True)
    path = target / "differential.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "feature",
                "mean_a",
                "mean_b",
                "difference",
                "p_value",
                "p_adjusted",
                "neg_log10_p",
                "significant",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    run = AnalysisRun(
        run_id=run_id,
        recipe="differential-abundance",
        input_path=str(input_path),
        input_sha256=digest,
        params=params.model_dump(),
        samples=0,
        genes=len(rows),
        edges=0,
        outputs={"differential": str(path)},
        tool=f"gaxis {__version__}",
    )
    (target / "analysis.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return run
