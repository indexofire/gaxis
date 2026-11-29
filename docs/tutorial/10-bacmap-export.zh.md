# 10 bacmap 结果 → gaxis 网络图

## 目标

直接使用 **bacmap 已完成的 run** 中的 AMR 结果，而不是原始 reads：导出表 → 计算共现 → 出发表级网络图。
不重跑任何 AMR 工具。

## 导出表

```bash
python integrations/bacmap_export.py \
  --run-dir ~/.local/share/bacmap/results/runs/<run-id> \
  --out data/bacmap-export
```

输出：

```
data/bacmap-export/amr_long.csv   sample,gene,gene_class
data/bacmap-export/metadata.csv   sample,species,serotype
data/bacmap-export/export.json    samples、amr_rows、来源
```

参考适配器约 100 行，只用标准库，不 import bacmap 或 gaxis。bacmap 内部也可以用其 query/result 工具
生成同样的表；契约就是这两个 CSV。

## 一步完成（可选）

如果手上是长表，`--run-analysis` 会先跑 recipe 关联的分析：

```bash
pixi run gaxis recipe render amr-network \
  --data data/bacmap-export/amr_long.csv --run-analysis \
  --min-prevalence 0.3 --min-support 2 \
  --out data/figures
```

manifest 会同时记录 `recipe_id` 与 `analysis_run_id`。**复合 recipe** 可以一步出多面板：

```bash
pixi run gaxis recipe render amr-summary \
  --data data/bacmap-export/amr_long.csv --run-analysis \
  --min-prevalence 0.3 --color-map palette.json \
  --out data/figures
```

它只跑一次共现分析，按合成预设重渲染网络与流行率两个面板，返回带 A/B 标注的 1×2
`CompositionManifest`。已有表时用 `--table edges=... --table nodes=...`，不带 `--run-analysis`。
bacmap 仍可以先算好表再调用。

## 分析与出图

```bash
pixi run gaxis analysis run amr-cooccurrence \
  --input data/bacmap-export/amr_long.csv --out data/analysis \
  --min-prevalence 0.3 --min-support 2

pixi run gaxis render \
  --data data/analysis/<run_id>/edges.csv \
  --chart network --x source --y target --weight weight \
  --color-map data/analysis/<run_id>/palette.json \
  --preset asm --out data/figures
```

真实例子（20 株 Salmonella、121 条 AMR 记录；`--min-prevalence 0.3` 下 9 个基因、20 条边）：

![bacmap 网络图示例](/gaxis/assets/example-bacmap-network.png)

`--min-prevalence` 既是科学选择也是排版选择：调低会显示更多基因、网络更密；主图可调高，密集版本放补充材料。

## 多面板（网络 + 流行率）

```bash
pixi run gaxis recipe render amr-network   --data data/analysis/<amr>/edges.csv --color-map data/analysis/<amr>/palette.json   --out data/panels
pixi run gaxis recipe render amr-prevalence-bar   --data data/analysis/<amr>/nodes.csv --color-map data/analysis/<amr>/palette.json   --out data/panels

pixi run gaxis compose \
  --panels data/panels/<network-id>/manifest.json,data/panels/<bar-id>/manifest.json \
  --layout 1x2 --preset asm --uniform --out data/figures
```

`--uniform` 会按合成预设与单元格尺寸重渲染两个面板；条形图 recipe 默认把长基因名旋转 90°，1×2 页面仍然可读。

![bacmap 多面板示例](/gaxis/assets/example-bacmap-composite.png)

## 三面板（网络 + 树 + 流行率）

```bash
# 1) SNP 树转表（带 tip metadata）
pixi run gaxis analysis run newick-to-table \
  --input results/tree.nwk --metadata metadata.csv --out data/analysis

# 2) 一次复合调用
pixi run gaxis recipe render amr-tree-summary \
  --data data/bacmap-export/amr_long.csv --run-analysis \
  --table tree_edges=data/analysis/<tree-run>/tree_edges.csv \
  --out data/figures
```

AMR 分析提供网络与流行率面板，`tree_edges` 提供树；树和网络自动共享 AMR class 调色板。
布局 2×2，A/B/C/D 分别为：网络、树、基因流行率、类别流行率。

如果 bacmap run 里有 cgMLST 树（`cgmlst/*/core.treefile`），宿主工具会自动用
`newick-to-table` 转换并合并 summary 里的 `species`/`serotype`/`st`，然后选择**确实有差异**的
最丰富列：`source` → `st` → `species`；没有 summary 时退回无注释树。可用
`tree_annotation="species"|"st"|"source"|"none"` 强制列或强制无注释树。下图为真实 bacmap
cgMLST run + AMR 调用，tip 按 ST 着色；完整边界与故障排查见
[bacmap 集成](../bacmap-integration.zh.md)。

![三面板示例](/gaxis/assets/example-amr-tree-summary.png)

## 宿主脚本（一次 MCP 调用）

`integrations/bacmap_run_figure.py` 就是薄宿主编排：

```bash
export GAXIS_MCP_TOKEN=...
pixi run gaxis-mcp --transport http --port 8770 &
python integrations/bacmap_run_figure.py \
  --run-dir ~/.local/share/bacmap/results/runs/<id> \
  --out data/figures --url http://127.0.0.1:8770/mcp \
  --token "$GAXIS_MCP_TOKEN" --recipe amr-summary --min-prevalence 0.3
```

它导出 `amr_long.csv`，调用 `render_figure_recipe(run_analysis=true)`，打印合成图、分析 run id
和两个面板脚本。这段约 60 行的代码就是 bacmap 工具里该有的内容；业务逻辑仍在 bacmap 与 gaxis。

## 仍留在 bacmap 的事

- 组装、分型、血清型、AMR 调用、cgMLST；
- 样本/run 元数据与访问控制；
- 决定哪些样本进入这张图。

gaxis 只看到导出的表，计算共现，并在 `analysis.json` 记录输入 hash。

## 检查点

- [ ] `export.json` 有 run 路径与行数；
- [ ] `amr_long.csv` 是"样本 × 观测基因"长表；
- [ ] `analysis.json` 有输入 sha256 与参数；
- [ ] 图 manifest 有数据/代码 hash，lint clean。
