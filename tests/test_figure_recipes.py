"""Figure recipes: curated table -> figure contracts."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from gaxis.errors import GaxisError
from gaxis.models.analysis import AmrCooccurrenceParams
from gaxis.models.recipe import ListFigureRecipesRequest, RenderFigureRecipeRequest
from gaxis.service import figure_recipes, render_figure_recipe

DATA = Path(__file__).parent / "data" / "amr_edges.csv"


def test_recipes_are_listed_and_filterable() -> None:
    result = figure_recipes()
    ids = {recipe.recipe_id for recipe in result.recipes}
    assert {"amr-network", "amr-prevalence-bar", "snp-tree"} <= ids
    networks = figure_recipes(ListFigureRecipesRequest(chart_type="network"))
    assert [recipe.recipe_id for recipe in networks.recipes] == ["amr-network"]


def test_render_amr_network_recipe(tmp_path: Path) -> None:
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-network",
            data_path=str(DATA),
            out_dir=str(tmp_path / "figures"),
        )
    )
    assert result.recipe_id == "amr-network"
    assert result.lint.ok, result.lint.format_text()
    assert result.outputs
    assert result.manifest["recipe_id"] == "amr-network"
    assert result.manifest["source"] == "figure_recipe"
    code = Path(result.code_path).read_text(encoding="utf-8")
    assert "import gaxis" not in code


def test_recipe_contract_violation_is_explicit(tmp_path: Path) -> None:
    table = tmp_path / "wrong.csv"
    table.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(GaxisError) as excinfo:
        render_figure_recipe(
            RenderFigureRecipeRequest(recipe_id="amr-network", data_path=str(table))
        )
    assert excinfo.value.code == "recipe_contract_violation"
    assert "source" in excinfo.value.message


def test_dry_run_does_not_execute(tmp_path: Path) -> None:
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-network",
            data_path=str(DATA),
            out_dir=str(tmp_path / "dry"),
            dry_run=True,
        )
    )
    assert result.outputs == []
    assert Path(result.code_path).is_file()


def test_recipe_render_honours_rotate_labels(tmp_path: Path) -> None:
    nodes = tmp_path / "nodes.csv"
    nodes.write_text(
        "gene,prevalence,gene_class,very_long_gene_name\n"
        "blaCTX-M-14,0.5,BETA-LACTAM,x\n"
        "blaTEM-1,0.4,BETA-LACTAM,x\n",
        encoding="utf-8",
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-prevalence-bar",
            data_path=str(nodes),
            out_dir=str(tmp_path / "rotated"),
            dry_run=True,
        )
    )
    code = Path(result.code_path).read_text(encoding="utf-8")
    assert "'rotate_labels': 90" in code or '"rotate_labels": 90' in code


def test_recipe_can_run_its_analysis_recipe(tmp_path: Path) -> None:
    table = tmp_path / "amr.csv"
    table.write_text(
        "sample,gene,gene_class\n"
        "S1,blaCTX-M,beta-lactam\nS1,sul1,sulfonamide\n"
        "S2,blaCTX-M,beta-lactam\nS2,sul1,sulfonamide\n"
        "S3,blaCTX-M,beta-lactam\nS3,sul1,sulfonamide\n",
        encoding="utf-8",
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-network",
            data_path=str(table),
            out_dir=str(tmp_path / "figures"),
            run_analysis=True,
        )
    )
    assert result.analysis_run_id
    assert result.manifest["analysis_run_id"] == result.analysis_run_id
    assert result.lint.ok, result.lint.format_text()


def test_recipe_without_analysis_rejects_run_analysis(tmp_path: Path) -> None:
    table = tmp_path / "edges.csv"
    table.write_text("parent,child,branch_length\nA,B,1\n", encoding="utf-8")
    with pytest.raises(GaxisError) as excinfo:
        render_figure_recipe(
            RenderFigureRecipeRequest(recipe_id="snp-tree", data_path=str(table), run_analysis=True)
        )
    assert excinfo.value.code == "analysis_not_supported"


def test_composite_recipe_runs_analysis_and_composes(tmp_path: Path) -> None:
    table = tmp_path / "amr.csv"
    table.write_text(
        "sample,gene,gene_class\n"
        "S1,blaCTX-M,beta-lactam\nS1,sul1,sulfonamide\n"
        "S2,blaCTX-M,beta-lactam\nS2,sul1,sulfonamide\n"
        "S3,blaCTX-M,beta-lactam\nS3,sul1,sulfonamide\n",
        encoding="utf-8",
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-summary",
            data_path=str(table),
            out_dir=str(tmp_path / "composite"),
            run_analysis=True,
        )
    )
    assert result.kind == "composite"
    assert result.figure_id.startswith("composition-")
    assert [panel["label"] for panel in result.panels] == ["A", "B"]
    assert result.composition["panels"]
    assert result.lint.ok, result.lint.format_text()


def test_composite_dry_run_is_refused(tmp_path: Path) -> None:
    table = tmp_path / "amr.csv"
    table.write_text("sample,gene,gene_class\nS1,a,b\n", encoding="utf-8")
    with pytest.raises(GaxisError) as excinfo:
        render_figure_recipe(
            RenderFigureRecipeRequest(recipe_id="amr-summary", data_path=str(table), dry_run=True)
        )
    assert excinfo.value.code == "dry_run_not_supported"


def test_tree_composite_accepts_tree_inputs(tmp_path: Path) -> None:
    amr = tmp_path / "amr.csv"
    amr.write_text(
        "sample,gene,gene_class\n"
        "S1,blaCTX-M,beta-lactam\nS1,sul1,sulfonamide\n"
        "S2,blaCTX-M,beta-lactam\nS2,sul1,sulfonamide\n"
        "S3,blaCTX-M,beta-lactam\nS3,sul1,sulfonamide\n",
        encoding="utf-8",
    )
    tree = tmp_path / "tree_edges.csv"
    tree.write_text(
        "parent,child,branch_length,is_tip,amr_class\n"
        "root,X,0.3,0,\nX,A,0.1,1,beta-lactam\nX,B,0.2,1,sulfonamide\n",
        encoding="utf-8",
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-tree-summary",
            data_path=str(amr),
            out_dir=str(tmp_path / "composite"),
            run_analysis=True,
            inputs={"tree_edges": str(tree)},
        )
    )
    assert result.kind == "composite"
    assert [panel["label"] for panel in result.panels] == ["A", "B", "C", "D"]
    assert result.lint.ok, result.lint.format_text()


def test_analysis_params_are_typed() -> None:
    with pytest.raises(ValidationError):
        RenderFigureRecipeRequest(
            recipe_id="amr-network",
            data_path="x.csv",
            analysis_params={"min_support": "not-a-number"},  # type: ignore[dict-item]
        )
    request = RenderFigureRecipeRequest(
        recipe_id="amr-network",
        data_path="x.csv",
        analysis_params=AmrCooccurrenceParams(min_prevalence=0.5),
    )
    assert request.analysis_params.min_prevalence == 0.5


def test_recipe_catalog_lists_all_kinds() -> None:
    from gaxis.service import recipe_catalog

    markdown = recipe_catalog()
    assert "amr-cooccurrence" in markdown
    assert "amr-tree-summary" in markdown
    assert "snp-tree" in markdown
    html = recipe_catalog(fmt="html")
    assert "<table>" in html
    assert "pcoa-grouped-scatter" in html


def test_recipe_catalog_is_bilingual() -> None:
    from gaxis.service import recipe_catalog

    zh = recipe_catalog(lang="zh")
    assert "分析 recipe" in zh
    assert "图 recipe" in zh


def test_composite_panel_order_and_layout_override(tmp_path: Path) -> None:
    table = tmp_path / "amr.csv"
    table.write_text(
        "sample,gene,gene_class\n"
        "S1,blaCTX-M,beta-lactam\nS1,sul1,sulfonamide\n"
        "S2,blaCTX-M,beta-lactam\nS2,sul1,sulfonamide\n",
        encoding="utf-8",
    )
    result = render_figure_recipe(
        RenderFigureRecipeRequest(
            recipe_id="amr-summary",
            data_path=str(table),
            out_dir=str(tmp_path / "reordered"),
            run_analysis=True,
            panel_order=["B", "A"],
            layout="2x1",
        )
    )
    assert [panel["recipe_id"] for panel in result.panels] == [
        "amr-prevalence-bar",
        "amr-network",
    ]
    assert [panel["label"] for panel in result.panels] == ["A", "B"]
    assert result.composition["layout"] == [2, 1]
    assert result.lint.ok, result.lint.format_text()


def test_bad_panel_order_is_rejected(tmp_path: Path) -> None:
    table = tmp_path / "amr.csv"
    table.write_text("sample,gene,gene_class\nS1,a,b\n", encoding="utf-8")
    with pytest.raises(GaxisError) as excinfo:
        render_figure_recipe(
            RenderFigureRecipeRequest(
                recipe_id="amr-summary",
                data_path=str(table),
                panel_order=["A", "Z"],
            )
        )
    assert excinfo.value.code == "bad_panel_order"
