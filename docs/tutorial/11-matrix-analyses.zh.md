# 11 矩阵分析：Mantel、PCoA、差异丰度

这些是**表 → 表**的标准方法 recipe；gaxis 不发明统计方法。距离、分组、特征计数来自上游
（bacmap 或论文 recipe）。

## Mantel 检验

输入（长表，恰好两个矩阵）：

```csv
sample_a,sample_b,matrix,distance
A,B,genetic,3
A,B,geographic,120
```

```bash
pixi run gaxis analysis run mantel --input distances.csv --permutations 999 --out data/analysis
pixi run gaxis recipe render mantel-scatter --data data/analysis/<run>/mantel_points.csv --out data/figures
```

输出 `mantel_points.csv`（`distance_a`、`distance_b`）与 `mantel.json`（r、置换 p）。散点 recipe
就是普通 x/y 图；r/p 应写在图注里。

## PCoA

输入：`sample_a,sample_b,distance`（一个距离矩阵）。

```bash
pixi run gaxis analysis run pcoa --input dm.csv --dimensions 2 \
  --metadata metadata.csv --out data/analysis
pixi run gaxis recipe render pcoa-grouped-scatter \
  --data data/analysis/<run>/pcoa_coordinates.csv --out data/figures
```

numpy 实现的经典 MDS；输出 `sample,axis1,axis2,explained_1,explained_2`，并并入 metadata 列
（`group` 在 `pcoa-grouped-scatter` 中作为 hue）。metadata 里缺失的样本写入 `metadata_missing.txt`。

## 差异丰度

输入：`sample,group,feature,abundance`。

```bash
pixi run gaxis analysis run differential-abundance \
  --input abundance.csv --group-a control --group-b treated --permutations 999 \
  --alpha 0.05 --out data/analysis
pixi run gaxis recipe render differential-bar \
  --data data/analysis/<run>/differential.csv --out data/figures --rotate-labels 45
```

输出：两组均值、差值、置换 p、BH 校正 p、`neg_log10_p`、`significant`
（`p_adjusted <= --alpha`，默认 0.05）。两个图 recipe：

```bash
pixi run gaxis recipe render differential-bar --data .../differential.csv
pixi run gaxis recipe render differential-volcano --data .../differential.csv
```

`differential-bar` 按显著性给差值着色；`differential-volcano` 画差值 vs `-log10(p)`，同样按显著性
着色，并在 `-log10(alpha)` 与 `difference=0` 画虚线参考线。水平阈值**跟随 `--alpha`**
（分析写入 `analysis.json`，例如 `--alpha 0.01` → 2.0）；仍可用 `--hline/--vline` 显式覆盖。不伪造星号；阈值记录在 `analysis.json`。

## 浏览 recipe

```bash
pixi run gaxis recipe catalog --out docs/recipes.md
pixi run gaxis recipe catalog --format html --out recipes.html
```

一页列出 analysis、figure、workflow recipe 及其输入契约和参数。

## 边界

- gaxis 不计算输入距离、排序输入或分组；
- 方法显式参数化（`--permutations`、`--dimensions`、`--group-a/--group-b`），参数写入 `analysis.json`；
- 多重检验用 BH，在一次运行内对特征校正。

## 检查点

- [ ] `analysis.json` 有输入 sha256 与参数；
- [ ] Mantel/PCoA/差异丰度输出的是表，不是图；
- [ ] 图 recipe 的 manifest 有数据/代码 hash，lint clean；
- [ ] 图注写明方法与校正方式。
