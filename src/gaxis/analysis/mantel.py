"""Mantel test: correlation between two distance matrices with label permutations."""

from __future__ import annotations

import csv
import hashlib
import itertools
from pathlib import Path

import numpy as np

from .. import __version__
from ..errors import GaxisError
from ..models.analysis import AnalysisRun, MantelParams

RECIPE_MANTEL = {
    "id": "mantel",
    "title": "Mantel test (distance matrices)",
    "input": "long table: sample_a,sample_b,matrix,distance (exactly two matrices)",
    "outputs": ["mantel_points.csv"],
    "params": ["permutations"],
    "engine": "python (numpy)",
    "note": "thin standard method; matrix construction and labels come from upstream",
}


def _read_pairs(path: Path) -> tuple[dict[tuple[str, str, str], float], list[str], list[str]]:
    delimiter = "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        header = reader.fieldnames or []
        required = ["sample_a", "sample_b", "matrix", "distance"]
        missing = [name for name in required if name not in header]
        if missing:
            raise GaxisError(
                "data_contract_violation",
                f"mantel requires {required}; missing {missing}",
                hint=f"available: {header}",
            )
        pairs: dict[tuple[str, str, str], float] = {}
        matrices: list[str] = []
        samples: set[str] = set()
        for row in reader:
            a = (row["sample_a"] or "").strip()
            b = (row["sample_b"] or "").strip()
            matrix = (row["matrix"] or "").strip()
            if not a or not b or a == b or not matrix:
                continue
            try:
                value = float(row["distance"])
            except ValueError:
                continue
            key = (a, b) if a < b else (b, a)
            pairs[(matrix, *key)] = value
            if matrix not in matrices:
                matrices.append(matrix)
            samples.update((a, b))
    if len(matrices) != 2:
        raise GaxisError(
            "data_contract_violation", f"expected exactly two matrices, got {matrices}"
        )
    return pairs, sorted(samples), sorted(matrices)


def _matrix(pairs: dict[tuple[str, str, str], float], samples: list[str], name: str) -> np.ndarray:
    n = len(samples)
    matrix = np.zeros((n, n), dtype=float)
    for i, a in enumerate(samples):
        for j, b in enumerate(samples):
            if i < j:
                matrix[i, j] = matrix[j, i] = pairs.get((name, a, b), pairs.get((name, b, a), 0.0))
    return matrix


def _pearson(left: np.ndarray, right: np.ndarray) -> float:
    a = left[np.triu_indices_from(left, k=1)]
    b = right[np.triu_indices_from(right, k=1)]
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def run_mantel(
    input_path: Path, *, out_dir: Path, params: MantelParams | None = None
) -> AnalysisRun:
    params = params or MantelParams()
    pairs, samples, matrices = _read_pairs(input_path)
    first = _matrix(pairs, samples, matrices[0])
    second = _matrix(pairs, samples, matrices[1])
    observed = _pearson(first, second)
    rng = np.random.default_rng(42)
    more_extreme = 0
    for _ in range(params.permutations):
        order = rng.permutation(len(samples))
        permuted = second[np.ix_(order, order)]
        if abs(_pearson(first, permuted)) >= abs(observed) - 1e-12:
            more_extreme += 1
    p_value = (more_extreme + 1) / (params.permutations + 1)

    digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
    run_id = hashlib.sha256(f"mantel-v1:{digest}:{params.model_dump_json()}".encode()).hexdigest()[
        :10
    ]
    target = out_dir / run_id
    target.mkdir(parents=True, exist_ok=True)
    points = target / "mantel_points.csv"
    with points.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample_a", "sample_b", "distance_a", "distance_b"])
        for a, b in itertools.combinations(samples, 2):
            i, j = samples.index(a), samples.index(b)
            writer.writerow([a, b, first[i, j], second[i, j]])
    import json

    (target / "mantel.json").write_text(
        json.dumps(
            {
                "r": round(observed, 8),
                "p_value": round(p_value, 8),
                "permutations": params.permutations,
                "matrices": matrices,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    run = AnalysisRun(
        run_id=run_id,
        recipe="mantel",
        input_path=str(input_path),
        input_sha256=digest,
        params=params.model_dump(),
        samples=len(samples),
        genes=0,
        edges=0,
        outputs={"points": str(points), "summary": str(target / "mantel.json")},
        tool=f"gaxis {__version__}",
    )
    (target / "analysis.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return run
