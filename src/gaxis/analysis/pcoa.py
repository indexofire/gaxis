"""Classical multidimensional scaling (PCoA) from a long distance table."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import numpy as np

from .. import __version__
from ..errors import GaxisError
from ..models.analysis import AnalysisRun, PcoaParams

RECIPE_PCOA = {
    "id": "pcoa",
    "title": "PCoA from a distance matrix",
    "input": "long table: sample_a,sample_b,distance",
    "outputs": ["pcoa_coordinates.csv"],
    "params": ["dimensions"],
    "engine": "python (numpy)",
    "note": "classical MDS; distances are supplied upstream",
}


def _read_distance(path: Path) -> tuple[list[str], np.ndarray]:
    delimiter = "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        header = reader.fieldnames or []
        required = ["sample_a", "sample_b", "distance"]
        missing = [name for name in required if name not in header]
        if missing:
            raise GaxisError(
                "data_contract_violation",
                f"pcoa requires {required}; missing {missing}",
                hint=f"available: {header}",
            )
        values: dict[tuple[str, str], float] = {}
        samples: list[str] = []
        for row in reader:
            a = (row["sample_a"] or "").strip()
            b = (row["sample_b"] or "").strip()
            if not a or not b or a == b:
                continue
            try:
                value = float(row["distance"])
            except ValueError:
                continue
            key = (a, b) if a < b else (b, a)
            values[key] = value
            for sample in (a, b):
                if sample not in samples:
                    samples.append(sample)
    if len(samples) < 3:
        raise GaxisError("data_contract_violation", "pcoa needs at least three samples")
    matrix = np.zeros((len(samples), len(samples)), dtype=float)
    for i, a in enumerate(samples):
        for j, b in enumerate(samples):
            if i < j:
                matrix[i, j] = matrix[j, i] = values.get((a, b), values.get((b, a), 0.0))
    return samples, matrix


def _read_metadata(path: Path) -> tuple[dict[str, dict[str, str]], list[str]]:
    delimiter = "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        header = reader.fieldnames or []
        aliases = ("sample", "tip", "id", "name", "genome", "strain", "isolate")
        key = next(
            (name for name in header if name.lower() in aliases), header[0] if header else ""
        )
        if not key:
            raise GaxisError("data_contract_violation", "metadata table has no key column")
        columns = [name for name in header if name != key]
        records: dict[str, dict[str, str]] = {}
        for row in reader:
            value = (row.get(key) or "").strip()
            if value:
                records[value] = {name: (row.get(name) or "").strip() for name in columns}
    if not records:
        raise GaxisError("empty_input", "metadata table has no rows")
    return records, columns


def run_pcoa(
    input_path: Path,
    *,
    out_dir: Path,
    params: PcoaParams | None = None,
    metadata_path: Path | None = None,
) -> AnalysisRun:
    params = params or PcoaParams()
    samples, distance = _read_distance(input_path)
    n = len(samples)
    centering = np.eye(n) - np.ones((n, n)) / n
    gram = -0.5 * centering @ (distance**2) @ centering
    eigenvalues, eigenvectors = np.linalg.eigh(gram)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = eigenvalues[order]
    eigenvectors = eigenvectors[:, order]
    positive = eigenvalues > 1e-12
    if not positive.any():
        raise GaxisError("degenerate_distance", "distance matrix has no positive eigenvalues")
    total = float(eigenvalues[positive].sum())
    dimensions = min(params.dimensions, int(positive.sum()))
    coordinates = eigenvectors[:, :dimensions] * np.sqrt(eigenvalues[:dimensions])
    explained = eigenvalues[:dimensions] / total

    digest = hashlib.sha256(input_path.read_bytes()).hexdigest()
    run_id = hashlib.sha256(f"pcoa-v1:{digest}:{params.model_dump_json()}".encode()).hexdigest()[
        :10
    ]
    target = out_dir / run_id
    target.mkdir(parents=True, exist_ok=True)
    metadata: dict[str, dict[str, str]] = {}
    metadata_columns: list[str] = []
    if metadata_path is not None:
        metadata, metadata_columns = _read_metadata(metadata_path)
        missing = [sample for sample in samples if sample not in metadata]
        if missing:
            (target / "metadata_missing.txt").write_text(
                "\n".join(missing) + "\n", encoding="utf-8"
            )
    path = target / "pcoa_coordinates.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        fieldnames = ["sample", *[f"axis{i + 1}" for i in range(dimensions)]]
        fieldnames += [f"explained_{i + 1}" for i in range(dimensions)]
        fieldnames += metadata_columns
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for index, sample in enumerate(samples):
            row: dict[str, object] = {"sample": sample}
            for axis in range(dimensions):
                row[f"axis{axis + 1}"] = round(float(coordinates[index, axis]), 8)
                row[f"explained_{axis + 1}"] = round(float(explained[axis]), 8)
            row.update(metadata.get(sample, {}))
            writer.writerow(row)
    run = AnalysisRun(
        run_id=run_id,
        recipe="pcoa",
        input_path=str(input_path),
        input_sha256=digest,
        params={
            **params.model_dump(),
            "metadata": str(metadata_path) if metadata_path else "",
            "metadata_columns": metadata_columns,
        },
        samples=n,
        genes=0,
        edges=0,
        outputs={"coordinates": str(path)},
        tool=f"gaxis {__version__}",
    )
    (target / "analysis.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return run
