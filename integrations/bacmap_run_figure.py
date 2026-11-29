#!/usr/bin/env python3
"""Reference host call: bacmap run -> exported tables -> gaxis composite recipe.

This is the thin host-side orchestration that belongs next to bacmap (or in a
bacmap tool): export the run's AMR table, then call the gaxis MCP tool
``render_figure_recipe`` with ``run_analysis=true``. gaxis runs the
co-occurrence analysis, renders the network + prevalence panels and returns a
composition manifest. No AMR tool is re-run.

    python integrations/bacmap_run_figure.py \
      --run-dir ~/.local/share/bacmap/results/runs/<id> \
      --out data/figures --url http://127.0.0.1:8770/mcp \
      --token "$GAXIS_MCP_TOKEN" --recipe amr-summary
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bacmap_export import export

from gaxis.client import GaxisClient
from gaxis.models.recipe import RenderFigureRecipeRequest


async def run(args: argparse.Namespace) -> None:
    out = args.out.expanduser().resolve()
    export_dir = out / "bacmap-export"
    manifest = export(args.run_dir.expanduser().resolve(), export_dir)
    print(
        f"exported {manifest['samples']} samples / {manifest['amr_rows']} AMR rows", file=sys.stderr
    )

    token = args.token or os.environ.get("GAXIS_MCP_TOKEN", "")
    if not token:
        raise SystemExit("set --token or GAXIS_MCP_TOKEN")
    data_path = manifest["outputs"]["amr_long"]
    inputs: dict[str, str] = {}
    for item in args.input or []:
        key, separator, value = item.partition("=")
        if not separator:
            raise SystemExit(f"expected key=path, got {item!r}")
        inputs[key.strip()] = value.strip()
    if args.tree_edges:
        inputs["tree_edges"] = str(args.tree_edges.expanduser().resolve())
    async with GaxisClient(args.url, token=token, timeout_s=args.timeout) as client:
        result = await client.render_figure_recipe(
            RenderFigureRecipeRequest(
                recipe_id=args.recipe,
                data_path=data_path,
                out_dir=str(out / "figure"),
                run_analysis=True,
                inputs=inputs,
                analysis_params={
                    "min_prevalence": args.min_prevalence,
                    "min_support": args.min_support,
                },
            )
        )
    print(f"figure: {result.figure_id}")
    print(f"analysis: {result.analysis_run_id}")
    for output in result.outputs:
        print(f"wrote: {output.path}")
    if result.panels:
        for panel in result.panels:
            print(f"panel {panel['label']}: {panel['recipe_id']} {panel['code_path']}")
    print(result.lint.format_text())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8770/mcp")
    parser.add_argument("--token", default="")
    parser.add_argument("--recipe", default="amr-summary")
    parser.add_argument(
        "--tree-edges",
        type=Path,
        help="tree_edges.csv for amr-tree-summary (from gaxis newick-to-table)",
    )
    parser.add_argument("--input", action="append", help="extra recipe input key=path (repeatable)")
    parser.add_argument("--min-prevalence", type=float, default=0.3)
    parser.add_argument("--min-support", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
