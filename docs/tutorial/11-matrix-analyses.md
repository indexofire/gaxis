# 11 Matrix analyses: Mantel, PCoA, differential abundance

These recipes are **table → table** steps for standard methods; gaxis does not invent
statistics. Distances, group labels and feature counts come from upstream (bacmap or a paper
recipe).

## Mantel test

Input (long, exactly two matrices):

```csv
sample_a,sample_b,matrix,distance
A,B,genetic,3
A,B,geographic,120
```

```bash
pixi run gaxis analysis run mantel --input distances.csv --permutations 999 --out data/analysis
pixi run gaxis recipe render mantel-scatter --data data/analysis/<run>/mantel_points.csv --out data/figures
```

Outputs `mantel_points.csv` (`distance_a`, `distance_b`) and `mantel.json` (r, permutation p).
The scatter recipe is a plain x/y plot; annotate r/p in the caption.

## PCoA

Input: `sample_a,sample_b,distance` (one distance matrix).

```bash
pixi run gaxis analysis run pcoa --input dm.csv --dimensions 2 \
  --metadata metadata.csv --out data/analysis
pixi run gaxis recipe render pcoa-grouped-scatter \
  --data data/analysis/<run>/pcoa_coordinates.csv --out data/figures
```

Classical MDS via numpy; output has `sample,axis1,axis2,explained_1,explained_2` plus the metadata
columns (`group` → hue in `pcoa-grouped-scatter`). Samples missing from the metadata are listed in
`metadata_missing.txt`.

## Differential abundance

Input: `sample,group,feature,abundance`.

```bash
pixi run gaxis analysis run differential-abundance \
  --input abundance.csv --group-a control --group-b treated --permutations 999 \
  --alpha 0.05 --out data/analysis
pixi run gaxis recipe render differential-bar \
  --data data/analysis/<run>/differential.csv --out data/figures --rotate-labels 45
```

Output: mean per group, difference, permutation p, BH-adjusted p, `neg_log10_p` and
`significant` (`p_adjusted <= --alpha`, default 0.05). Two figure recipes:

```bash
pixi run gaxis recipe render differential-bar --data .../differential.csv
pixi run gaxis recipe render differential-volcano --data .../differential.csv
```

`differential-bar` colours the difference by significance; `differential-volcano` plots
difference vs `-log10(p)`, coloured by significance, with dashed reference lines at
`-log10(alpha)` and `difference = 0`. The horizontal threshold **follows `--alpha`** through the
run's `analysis.json` (e.g. `--alpha 0.01` → 2.0); `--hline/--vline` still overrides explicitly.
No stars are invented; the threshold is in `analysis.json`.

## Discover recipes

```bash
pixi run gaxis recipe catalog --out docs/recipes.md
pixi run gaxis recipe catalog --format html --out recipes.html
```

One page lists analysis, figure and workflow recipes with input contracts and parameters.

## Boundaries

- gaxis does not compute the input distances, ordination inputs or groupings.
- All methods are explicit and parameterised (`--permutations`, `--dimensions`,
  `--group-a/--group-b`); parameters are in `analysis.json`.
- No p-hacking: multiple-testing correction is BH, applied across features in one run.

## Checkpoints

- [ ] `analysis.json` has the input sha256 and parameters;
- [ ] Mantel/PcoA/differential outputs are tables, not figures;
- [ ] the figure recipe manifest has data/code hashes and lint is clean;
- [ ] the caption states the method and correction.
