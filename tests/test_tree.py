"""Newick conversion and tree rendering in both backends."""

from __future__ import annotations

from pathlib import Path

import pytest

from gaxis.analysis.tree import parse_newick, run_newick_to_table
from gaxis.errors import GaxisError
from gaxis.models.tools import RenderRequest
from gaxis.service import render

NEWICK = "((A:0.1,B:0.2)X:0.3,(C:0.05,D:0.15)Y:0.25)root:0.0;"


def test_parse_newick_builds_edges() -> None:
    edges = parse_newick(NEWICK)
    assert len(edges) == 6
    assert {edge["child"] for edge in edges} == {"A", "B", "C", "D", "X", "Y"}
    assert all(edge["branch_length"] > 0 for edge in edges)


def test_parse_newick_strips_comments_and_quotes() -> None:
    edges = parse_newick("('a b':1.0,[&x=1]c:2.0)root;")
    assert {edge["child"] for edge in edges} == {"a b", "c"}


def test_parse_newick_rejects_garbage() -> None:
    with pytest.raises(GaxisError) as excinfo:
        parse_newick("(A,B")
    assert excinfo.value.code == "tree_parse_failed"


def _edges(tmp_path: Path, metadata: Path | None = None) -> Path:
    tree = tmp_path / "tree.nwk"
    tree.write_text(NEWICK, encoding="utf-8")
    run = run_newick_to_table(tree, out_dir=tmp_path / "out", metadata_path=metadata)
    return Path(run.outputs["tree_edges"])


def test_tree_renders_in_both_backends(tmp_path: Path) -> None:
    edges = _edges(tmp_path)
    for backend in ("python", "r"):
        result = render(
            RenderRequest(
                data_path=str(edges),
                out_dir=str(tmp_path / backend),
                chart_type="tree",
                x="parent",
                y="child",
                weight="branch_length",
                preset="asm",
                backend=backend,  # type: ignore[arg-type]
                formats=["pdf", "png"],
            )
        )
        assert result.lint.ok, result.lint.format_text()
        assert result.outputs
        code = Path(result.code_path).read_text(encoding="utf-8")
        assert "import gaxis" not in code


def test_metadata_columns_are_annotated(tmp_path: Path) -> None:
    metadata = tmp_path / "meta.csv"
    metadata.write_text(
        "tip,source,amr_class\nA,human,beta-lactam\nB,swine,beta-lactam\n"
        "C,human,tetracycline\nD,swine,tetracycline\n",
        encoding="utf-8",
    )
    edges = _edges(tmp_path, metadata)
    text = edges.read_text(encoding="utf-8")
    assert "source" in text
    assert "human" in text


def test_tree_hue_renders_in_both_backends(tmp_path: Path) -> None:
    metadata = tmp_path / "meta.csv"
    metadata.write_text("tip,source\nA,human\nB,swine\nC,human\nD,swine\n", encoding="utf-8")
    edges = _edges(tmp_path, metadata)
    for backend in ("python", "r"):
        result = render(
            RenderRequest(
                data_path=str(edges),
                out_dir=str(tmp_path / f"hue-{backend}"),
                chart_type="tree",
                x="parent",
                y="child",
                weight="branch_length",
                hue="source",
                preset="asm",
                backend=backend,  # type: ignore[arg-type]
                formats=["pdf", "png"],
            )
        )
        assert result.lint.ok, result.lint.format_text()


def test_metadata_rejects_an_empty_table(tmp_path: Path) -> None:
    metadata = tmp_path / "empty.csv"
    metadata.write_text("tip,source\n", encoding="utf-8")
    tree = tmp_path / "tree.nwk"
    tree.write_text(NEWICK, encoding="utf-8")
    with pytest.raises(GaxisError) as excinfo:
        run_newick_to_table(tree, out_dir=tmp_path / "out", metadata_path=metadata)
    assert excinfo.value.code == "empty_input"


def test_multiple_annotation_columns_render_in_both_backends(tmp_path: Path) -> None:
    metadata = tmp_path / "meta.csv"
    metadata.write_text(
        "tip,source,amr_class\nA,human,beta-lactam\nB,swine,beta-lactam\n"
        "C,human,tetracycline\nD,swine,tetracycline\n",
        encoding="utf-8",
    )
    edges = _edges(tmp_path, metadata)
    for backend in ("python", "r"):
        result = render(
            RenderRequest(
                data_path=str(edges),
                out_dir=str(tmp_path / f"multi-{backend}"),
                chart_type="tree",
                x="parent",
                y="child",
                weight="branch_length",
                hue="source",
                annotations=["amr_class"],
                preset="asm",
                backend=backend,  # type: ignore[arg-type]
                formats=["pdf", "png"],
            )
        )
        assert result.lint.ok, result.lint.format_text()


def test_metadata_matches_chewbacca_tip_suffixes(tmp_path: Path) -> None:
    tree = tmp_path / "tree.nwk"
    tree.write_text("(A___10_:0.1,B___2_:0.2)root;", encoding="utf-8")
    metadata = tmp_path / "meta.csv"
    metadata.write_text("sample,species\nA,Species_a\nB,Species_b\n", encoding="utf-8")
    run = run_newick_to_table(tree, out_dir=tmp_path / "out", metadata_path=metadata)
    text = Path(run.outputs["tree_edges"]).read_text(encoding="utf-8")
    assert "Species_a" in text
    assert "Species_b" in text


def test_tree_metadata_recipes_source_and_st(tmp_path: Path) -> None:
    from gaxis.models.recipe import RenderFigureRecipeRequest
    from gaxis.service import render_figure_recipe

    metadata = tmp_path / "meta.csv"
    metadata.write_text(
        "sample,source,st\nA,human,ST1\nB,swine,ST2\nC,human,ST1\nD,swine,ST2\n",
        encoding="utf-8",
    )
    edges = _edges(tmp_path, metadata)
    for recipe in ("snp-tree-source", "snp-tree-st"):
        result = render_figure_recipe(
            RenderFigureRecipeRequest(
                recipe_id=recipe,
                data_path=str(edges),
                out_dir=str(tmp_path / recipe),
            )
        )
        assert result.lint.ok, result.lint.format_text()
        code = Path(result.code_path).read_text(encoding="utf-8")
        assert "'hue': 'source'" in code or "'hue': 'st'" in code
        assert "legend_title = annotation_columns[0]" in code


def test_composite_panel_can_override_hue(tmp_path: Path) -> None:
    from gaxis.figures import load_figure_recipes

    recipe = next(item for item in load_figure_recipes() if item.recipe_id == "amr-tree-st-summary")
    panel = next(item for item in recipe.panels if item.recipe_id == "snp-tree-st")
    assert panel.hue is None
    assert panel.recipe_id == "snp-tree-st"
    assert {item.recipe_id for item in recipe.panels} == {
        "amr-network",
        "snp-tree-st",
        "amr-prevalence-bar",
        "amr-class-prevalence",
    }
