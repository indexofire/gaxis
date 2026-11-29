"""Mantel, PCoA and differential-abundance recipes (numpy only)."""

from __future__ import annotations

import csv
from pathlib import Path

from gaxis.analysis.differential import run_differential
from gaxis.analysis.mantel import run_mantel
from gaxis.analysis.pcoa import run_pcoa
from gaxis.models.analysis import DifferentialParams, PcoaParams

SAMPLES = ["A", "B", "C", "D"]
PAIRS = [(a, b) for i, a in enumerate(SAMPLES) for b in SAMPLES[i + 1 :]]
GENETIC = {(a, b): float(i + 1) for i, (a, b) in enumerate(PAIRS)}


def _mantel_table(path: Path) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample_a", "sample_b", "matrix", "distance"])
        for (a, b), value in GENETIC.items():
            writer.writerow([a, b, "genetic", value])
            writer.writerow([a, b, "geographic", value])
    return path


def test_mantel_correlated_matrices(tmp_path: Path) -> None:
    run = run_mantel(_mantel_table(tmp_path / "mantel.csv"), out_dir=tmp_path / "out")
    assert run.recipe == "mantel"
    assert run.samples == 4
    points = Path(run.outputs["points"])
    assert points.is_file()
    summary = Path(run.outputs["summary"]).read_text(encoding="utf-8")
    assert '"r":' in summary


def test_pcoa_coordinates(tmp_path: Path) -> None:
    table = tmp_path / "pcoa.csv"
    table.write_text(
        "sample_a,sample_b,distance\n"
        + "".join(f"{a},{b},{value}\n" for (a, b), value in GENETIC.items()),
        encoding="utf-8",
    )
    run = run_pcoa(table, out_dir=tmp_path / "out", params=PcoaParams(dimensions=2))
    lines = Path(run.outputs["coordinates"]).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 5
    header = lines[0]
    assert "axis1" in header
    assert "axis2" in header


def test_differential_abundance(tmp_path: Path) -> None:
    table = tmp_path / "diff.csv"
    rows = ["sample,group,feature,abundance"]
    for sample, group, value in (
        ("S1", "A", 1.0),
        ("S2", "A", 1.1),
        ("S3", "B", 5.0),
        ("S4", "B", 5.2),
    ):
        rows.append(f"{sample},{group},geneX,{value}")
    table.write_text("\n".join(rows) + "\n", encoding="utf-8")
    run = run_differential(
        table,
        out_dir=tmp_path / "out",
        params=DifferentialParams(permutations=99, group_a="A", group_b="B"),
    )
    text = Path(run.outputs["differential"]).read_text(encoding="utf-8")
    assert "geneX" in text
    assert "difference" in text


def test_matrix_recipe_figures(tmp_path: Path) -> None:
    from gaxis.models.recipe import RenderFigureRecipeRequest
    from gaxis.service import render_figure_recipe

    mantel = run_mantel(_mantel_table(tmp_path / "m.csv"), out_dir=tmp_path / "out")
    tree = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="mantel-scatter",
            data_path=mantel.outputs["points"],
            out_dir=str(tmp_path / "figs"),
        )
    )
    assert tree.lint.ok, tree.lint.format_text()


def test_pcoa_joins_metadata(tmp_path: Path) -> None:
    table = tmp_path / "pcoa.csv"
    table.write_text(
        "sample_a,sample_b,distance\n"
        + "".join(f"{a},{b},{value}\n" for (a, b), value in GENETIC.items()),
        encoding="utf-8",
    )
    metadata = tmp_path / "meta.csv"
    metadata.write_text("sample,group\nA,case\nB,case\nC,control\nD,control\n", encoding="utf-8")
    run = run_pcoa(
        table, out_dir=tmp_path / "out", params=PcoaParams(dimensions=2), metadata_path=metadata
    )
    text = Path(run.outputs["coordinates"]).read_text(encoding="utf-8")
    assert "group" in text
    assert "case" in text


def test_pcoa_grouped_recipe(tmp_path: Path) -> None:
    from gaxis.models.recipe import RenderFigureRecipeRequest
    from gaxis.service import render_figure_recipe

    table = tmp_path / "pcoa.csv"
    table.write_text(
        "sample_a,sample_b,distance\n"
        + "".join(f"{a},{b},{value}\n" for (a, b), value in GENETIC.items()),
        encoding="utf-8",
    )
    metadata = tmp_path / "meta.csv"
    metadata.write_text("sample,group\nA,case\nB,case\nC,control\nD,control\n", encoding="utf-8")
    run = run_pcoa(
        table, out_dir=tmp_path / "out", params=PcoaParams(dimensions=2), metadata_path=metadata
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="pcoa-grouped-scatter",
            data_path=run.outputs["coordinates"],
            out_dir=str(tmp_path / "figs"),
        )
    )
    assert result.lint.ok, result.lint.format_text()


def test_differential_significance_and_figures(tmp_path: Path) -> None:
    table = tmp_path / "diff.csv"
    rows = ["sample,group,feature,abundance"]
    for sample, group, value in (
        ("S1", "A", 1.0),
        ("S2", "A", 1.1),
        ("S3", "B", 5.0),
        ("S4", "B", 5.2),
    ):
        rows.append(f"{sample},{group},geneX,{value}")
    table.write_text("\n".join(rows) + "\n", encoding="utf-8")
    run = run_differential(
        table,
        out_dir=tmp_path / "out",
        params=DifferentialParams(permutations=99, group_a="A", group_b="B"),
    )
    text = Path(run.outputs["differential"]).read_text(encoding="utf-8")
    assert "significant" in text
    assert "neg_log10_p" in text

    from gaxis.models.recipe import RenderFigureRecipeRequest
    from gaxis.service import render_figure_recipe

    for recipe in ("differential-bar", "differential-volcano"):
        result = render_figure_recipe(
            RenderFigureRecipeRequest(
                recipe_id=recipe,
                data_path=run.outputs["differential"],
                out_dir=str(tmp_path / f"figs-{recipe}"),
            )
        )
        assert result.lint.ok, result.lint.format_text()


def test_volcano_threshold_follows_alpha(tmp_path: Path) -> None:
    from gaxis.models.recipe import RenderFigureRecipeRequest
    from gaxis.service import render_figure_recipe

    table = tmp_path / "diff.csv"
    table.write_text(
        "sample,group,feature,abundance\n"
        "S1,A,geneX,1.0\nS2,A,geneX,1.1\nS3,B,geneX,5.0\nS4,B,geneX,5.2\n",
        encoding="utf-8",
    )
    run = run_differential(
        table,
        out_dir=tmp_path / "out",
        params=DifferentialParams(permutations=99, group_a="A", group_b="B", alpha=0.01),
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="differential-volcano",
            data_path=run.outputs["differential"],
            out_dir=str(tmp_path / "fig"),
            dry_run=True,
        )
    )
    code = Path(result.code_path).read_text(encoding="utf-8")
    assert "'hlines': [2.0]" in code or '"hlines": [2.0]' in code
