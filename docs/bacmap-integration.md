# bacmap integration

gaxis is both a standalone CLI and a **figure service inside bacmap**. bacmap already owns the
run, the samples, AMR calls, typing and access control; gaxis turns exported tables into a
publication figure plus the standalone script and manifest that produced it.

This page documents the whole boundary: how the two processes talk, how tools are exposed and
gated, how a bacmap run becomes an AMR composite, what crosses the boundary, and how to diagnose
failures. The implementation lives in two places:

| Side | File | Responsibility |
|---|---|---|
| gaxis (reference) | `integrations/bacmap_upstream_gaxis.py` | generic MCP proxy, naming, data-class gating |
| gaxis (reference) | `integrations/bacmap_export.py`, `integrations/bacmap_run_figure.py` | CSV export and a host-side one-call example |
| bacmap (live) | `src/bacmap/interfaces/mcp/upstream/gaxis.py` | the installed generic adapter (`build_upstream`) |
| bacmap (live) | `src/bacmap/interfaces/mcp/upstream/amr_figure.py` | composed `bacmap_chart_amr_summary` tool |

## 1. Two layers, one boundary

```
┌──────────────────────────── bacmap ────────────────────────────┐
│ run results (assembly, AMR, typing, cgMLST, summaries)        │
│        │                                                       │
│        ├── generic adapter: bacmap_chart_<gaxis tool>          │
│        └── composed tool:   bacmap_chart_amr_summary           │
│                         │ MCP client, JSON, bearer auth        │
└─────────────────────────┼──────────────────────────────────────┘
                          ▼
             gaxis MCP server (Streamable HTTP)
             ├─ 12 tools (health, render, recipes, KB, …)
             ├─ service.kernel: spec → code → run → lint → manifest
             └─ podman sandbox for paper code
```

**Layer 1 — generic proxy.** Every visible gaxis tool becomes `bacmap_chart_<name>`. This is a
thin mapping: no paper logic, no chart logic, no cache. A host can call `describe_data_schema`,
`render_chart_from_data`, `render_figure_recipe`, KB search, paper ingest, etc. without importing
gaxis.

**Layer 2 — composed AMR figure.** `bacmap_chart_amr_summary` is bacmap-specific orchestration:
it reads a finished run, exports the AMR calls that already exist, optionally converts the cgMLST
tree, and calls gaxis `render_figure_recipe` **once**. It does not re-run AMR calling, assembly,
typing or cgMLST.

The important rule for both layers: **only tables and figure metadata cross the boundary**. Raw
reads, databases, sample access control and run state stay in bacmap.

## 2. Topology and startup order

- gaxis runs as its own process. bacmap never imports `gaxis.service` or any renderer.
- Transport is **Streamable HTTP** with a mandatory bearer token. `stdio` exists for local
  debugging only and is not a production deployment.
- Startup order does not matter. If gaxis is down, the adapter returns a JSON error; it must never
  crash a bacmap turn.
- The adapter performs a cheap TCP preflight before entering the MCP SDK, so "server down" is an
  immediate, readable error instead of an anyio task-group failure.

## 3. Quick start

### 3.1 Start gaxis

```bash
export GAXIS_MCP_TOKEN="$(openssl rand -hex 24)"
pixi run gaxis-mcp --transport http --host 127.0.0.1 --port 8770
# endpoint: http://127.0.0.1:8770/mcp
```

`gaxis-mcp` refuses to start HTTP without a token. `health` is read-only and safe to poll.

### 3.2 Configure bacmap

```bash
export BACMAP_GAXIS_URL="http://127.0.0.1:8770/mcp"
export BACMAP_GAXIS_TOKEN="$GAXIS_MCP_TOKEN"
```

| Variable | Meaning |
|---|---|
| `BACMAP_GAXIS_URL` | gaxis MCP endpoint. Unset ⇒ the whole upstream is disabled; bacmap behaves exactly as before. |
| `BACMAP_GAXIS_TOKEN` | Bearer token; must match `GAXIS_MCP_TOKEN` on gaxis. |
| `BACMAP_GAXIS_ALLOW_REMOTE` | `1` allows a non-loopback/private endpoint. Only valid for profiles capped at D1. |

The adapter accepts only loopback, private or link-local addresses by default. A public endpoint is
ignored unless `BACMAP_GAXIS_ALLOW_REMOTE=1` **and** the profile ceiling is D0–D1.

When gaxis is registered, bacmap logs a line like:

```
gaxis upstream: 7 tool(s) exposed at ceiling D1
```

The count depends on the profile: 7 at D1, 12 at D4, plus `bacmap_chart_amr_summary` when D3
local data is allowed.

### 3.3 Smoke test

```bash
# from the gaxis checkout: real HTTP + auth + render + gating
pixi run pytest -q tests/test_mcp.py tests/test_bacmap_upstream.py

# from the bacmap checkout: adapter registration and tree selection
pixi run pytest -q tests/unit/test_gaxis_upstream.py
```

## 4. Tool exposure and data classes

gaxis declares a `data_class` for every tool. Hosts use it to decide what may even be **seen** by
the model.

| gaxis tool | class | what it touches |
|---|---|---|
| `health` | D1 | nothing |
| `plan_chart_from_brief` | D1 | brief + KB |
| `search_chart_assets` | D1 | paper corpus |
| `get_chart_manifest` | D1 | paper corpus |
| `ingest_paper` | D1 | paper source (network opt-in) |
| `reproduce_chart_code` | D1 | paper code in sandbox |
| `list_figure_recipes` | D1 | recipe catalog |
| `describe_data_schema` | D3 | local user table |
| `render_chart_from_data` | D3 | local user table |
| `adapt_chart_code` | D3 | local user table + KB |
| `render_figure_recipe` | D3 | local user table |
| `compose_panels` | D3 | already-rendered local figures |

Consequences:

| bacmap profile | ceiling | tools visible |
|---|---|---|
| `cloud` | D1 | 7 (the D1 rows above) |
| `local-trusted` | D4 | all 12 |
| `local-trusted` + AMR tool | D4 | 12 + `bacmap_chart_amr_summary` |

The D3 tools are **not registered at all** under a D1 profile — the model cannot see them, and a
direct call is rejected before it leaves the process. Gating is doubled:

1. **registration** — only tools at or below the profile ceiling are registered;
2. **call time** — `GaxisUpstream.call` checks the spec again.

Both fail closed with JSON errors. Do not widen the profile at runtime to "just render one local
table"; launch bacmap with the profile that matches the data.

### 4.1 Naming and schema

- Registered name: `bacmap_chart_<gaxis tool name>`, for example
  `bacmap_chart_describe_data_schema`, `bacmap_chart_render_figure_recipe`.
- Each handler takes one `params` object, matching bacmap's legacy tool convention:
  `{"params": {...}}`; the generated pydantic model produces the MCP JSON Schema under `$defs`.
- Descriptions are prefixed `[gaxis/<data class>]` so the model can see the data boundary.
- MCP **resources** (`gaxis://recipes/catalog*`) are not proxied; the generic adapter exposes
  tools only. Hosts that need the catalog use `list_figure_recipes` or the CLI.

## 5. The composed AMR tool

```python
bacmap_chart_amr_summary(
    run_id: str,
    min_prevalence: float = 0.3,
    min_support: int = 2,
    tree_edges_path: str | None = None,
    tree_annotation: str = "auto",   # auto | source | st | species | none
    out_dir: str | None = None,
)
```

It is registered only when **all** of these hold:

1. the profile allows D3 data;
2. `BACMAP_GAXIS_URL` is set;
3. the endpoint is loopback/private (or explicitly remote + D1).

### 5.1 What it reads from a run

```
<BACMAP_HOME>/results/runs/<run_id>/
  <sample>/amr/amrfinderplus.tsv          # Element symbol + Class
  <sample>/report/<sample>_summary.json   # species, serotype, MLST st
  cgmlst/<scheme>/core.treefile            # optional
```

It exports:

```csv
# amr_long.csv
sample,gene,gene_class
24CPE1001,erm(Q),LINCO/SAMIDE/MACROLIDE/STREPTOGRAMIN
...
```

and, when a tree is present, a metadata table:

```csv
sample,species,serotype,st
24CPE1001,Clostridium_perfringens,N/A,887
...
```

The tree is converted with the **gaxis CLI** (`newick-to-table --metadata`), not reimplemented in
bacmap. chewBBACA duplicate suffixes such as `24CPE1001___10_` are normalised by gaxis before the
metadata join; a tip with no matching sample stays unannotated.

### 5.2 Recipe selection

| Run content / request | Recipe | Layout |
|---|---|---|
| no tree | `amr-summary` | 1×2: network + gene prevalence |
| external `tree_edges_path` | `amr-tree-summary` | 2×2: network + tree (`amr_class`) + prevalence + class; `tree_annotation` is only for auto-detected trees |
| cgMLST + varied `source` | `amr-tree-source-summary` | 2×2: tree coloured by source |
| cgMLST + varied `st` | `amr-tree-st-summary` | 2×2: tree coloured by MLST ST |
| cgMLST + other metadata | `amr-tree-metadata-summary` | 2×2: tree coloured by species |
| cgMLST, no summaries | `amr-sample-tree-summary` | 2×2: plain tree |
| `tree_annotation="none"` | `amr-sample-tree-summary` | plain tree, even if metadata exists |
| `tree_annotation="species"` / `"st"` / `"source"` | matching recipe | explicit, validated |

`auto` picks the richest column that **actually varies** (ignoring `NA`, `N/A`, `-`, `UNKNOWN`):
`source` > `st` > `species`. An explicit choice is validated against the metadata columns and
values; an invalid value returns a readable error instead of silently falling back.

`amr_class` comes from gaxis's AMR analysis, not from the tree. When a tree is coloured by
species/ST/source, the network and prevalence panels still use the AMR-class palette; the tree
legend names the actual column (`st`, `source`, …).

### 5.3 Output

Default output root: `BACMAP_HOME/results/figures/<run_id>/`.

```
<out_dir>/
  export/amr_long.csv
  tree/metadata.csv
  tree/<run>/tree_edges.csv
  figure/composition-<hash>.pdf
  figure/composition-<hash>.png
  figure/composition-<hash>.json        # CompositionManifest
  figure/panels/<figure-id>/figure.py   # standalone, no gaxis import
  figure/panels/<figure-id>/manifest.json
```

The tool returns a JSON string:

```json
{
  "figure_id": "composition-5cda82e92d",
  "kind": "composite",
  "analysis_run_id": "eac3ca236c",
  "outputs": [".../composition-5cda82e92d.pdf", ".../composition-5cda82e92d.png"],
  "panels": [
    {"recipe_id": "amr-network", "label": "A", "figure_id": "network-...", "code_path": "..."},
    {"recipe_id": "snp-tree-st", "label": "B", "figure_id": "tree-...", "code_path": "..."}
  ],
  "lint_ok": true,
  "out_dir": "/home/.../results/figures/<run_id>"
}
```

Each panel has its own `figure.py`/`figure.R`, `manifest.json`, `data.sha256` and `code_sha256`;
the composition manifest ties the panels together. Treat this directory, not the PNG alone, as the
deliverable.

### 5.4 Web AI assistant

The built-in Web assistant (pydantic-ai) now registers the same gaxis tools as the MCP
adapter, under the same names (`bacmap_chart_*`), through `_GaxisChatTooling`:

- D1 gaxis tools are available to all roles when `BACMAP_GAXIS_URL` is set;
- D3 tools (`render_chart_from_data`, `render_figure_recipe`, `compose_panels`, …) require a
  trusted role (`can_read_all`) and a ceiling ≥ D3;
- `bacmap_chart_amr_summary` additionally checks that a non-admin actor owns the run;
- `ingest_paper` and `reproduce_chart_code` are deliberately **not** registered in chat: they are
  long network/sandbox jobs and belong in a plan/task with approval.

The assistant can therefore answer "draw the AMR summary for run X" by calling the composed tool.
A successful render also emits a `bacmap.figure_ref` AG-UI event, persisted as a chat card. The card
previews the PNG and links the PNG/PDF through a session- and run-scoped read-only endpoint; figure
paths are resolved only below `results/figures/<run_id>` and the run ownership check is repeated.
CSV/TSV attachments are uploaded per chat session and exposed to the model only as
`attachment:<id>`; the tool layer resolves that token to a session-owned file and refuses any other
`data_path`. Generic renders are copied into the session's artifact directory, so their figure card
uses a session-scoped route rather than a run-scoped one.

### 5.5 Explicit escape hatches (opt-in, never silent)

Two dangerous capabilities are available only through explicit configuration:

**Cloud LLM with D3.** In bacmap `config.toml`:

```toml
[llm.data_policy]
cloud_max_data_class = "D3"
cloud_allow_d3 = true
```

`cloud_allow_d3` only unlocks D3; D4 still requires the debug double switch
(`BACMAP_DEBUG=1` + `BACMAP_DEBUG_ALLOW_CLOUD_D4=1`). Once enabled, sequence/alignment-level
data is sent to the cloud model and cannot be recalled.

**Arbitrary local paths in chat.** In `config.toml`:

```toml
[web.chat.builtin]
allow_arbitrary_paths = true
```

This lets a trusted role pass absolute `data_path` / `schema_path` / `input` paths to gaxis instead
of `attachment:<id>`. It is effective only when:

- the actor has `can_read_all` (admin/analyst), **and**
- the LLM endpoint is not `cloud` (unless debug double switch is on), **and**
- bacmap is in debug mode, or Web auth is disabled (single-user local installation).

A relative path is always rejected. Attachments remain the default and the safer path.

Long gaxis actions are **not** direct chat tools. `ingest_paper` and `reproduce_chart_code` are
created as an approved `research` task (`analysis: "gaxis"`, `gaxis_action: "ingest" | "reproduce"`):
the user confirms the plan in the console, then the task runs the gaxis MCP call in the background
and records the result in the task timeline.

### 5.5 Raw MCP equivalent

The composed tool is convenient, but it is not magic. The same result can be produced explicitly:

```bash
# 1) export (host-side reference)
python integrations/bacmap_export.py \
  --run-dir ~/.local/share/bacmap/results/runs/<run_id> \
  --out /tmp/bacmap-export

# 2) render the recipe over MCP
pixi run gaxis recipe render amr-summary \
  --data /tmp/bacmap-export/amr_long.csv --run-analysis \
  --min-prevalence 0.3 --min-support 2 \
  --out /tmp/bacmap-figure
```

For a tree, first convert the Newick file and pass it as `tree_edges`:

```bash
pixi run gaxis analysis run newick-to-table \
  --input cgmlst/cpe/core.treefile --metadata metadata.csv --out /tmp/tree

pixi run gaxis recipe render amr-tree-st-summary \
  --data /tmp/bacmap-export/amr_long.csv --run-analysis \
  --table tree_edges=/tmp/tree/<run>/tree_edges.csv \
  --out /tmp/bacmap-figure
```

## 6. Data contracts

### 6.1 AMR long table

| Column | Required | Meaning |
|---|---|---|
| `sample` | yes | bacmap sample id |
| `gene` | yes | observed AMR element symbol |
| `gene_class` | no | AMR class; defaults to `unclassified` |

One row per observed gene per sample. Duplicate calls and `NA` symbols are dropped by the
exporter. This is the same contract used by `gaxis analysis run amr-cooccurrence`.

### 6.2 Tree metadata

| Column | Meaning |
|---|---|
| `sample` / `tip` | tip name; chewBBACA suffixes are normalised |
| `species` | species call |
| `serotype` | serotype if the organism has one |
| `st` | MLST sequence type |
| `source` | optional host metadata (food, host, environment, …) |

Unknown values must be `NA`, `N/A`, `-` or empty; they are not treated as categories for
"varied" detection. A tree with metadata but no variation still renders; `auto` falls back to
species.

### 6.3 What is not exported

- raw reads and assemblies;
- the bacmap database or sample ACLs;
- per-sample QC tables unless a recipe explicitly asks for them.

If a future figure needs another table, add a narrow exporter and a recipe; do not send a run
directory to gaxis.

## 7. Error handling and troubleshooting

Generic tools keep gaxis's stable error codes:

```json
{"error": "...", "code": "unknown_column", "message": "...", "hint": "available columns: [...]"}
```

| Symptom | Cause | Fix |
|---|---|---|
| no `bacmap_chart_*` tools | `BACMAP_GAXIS_URL` unset | set URL and token, restart bacmap |
| tools disappear after setting a public URL | remote endpoint rejected | use loopback/private, or `BACMAP_GAXIS_ALLOW_REMOTE=1` with D1 only |
| HTTP 401 | token mismatch | use the same `GAXIS_MCP_TOKEN` on both sides |
| `above the profile ceiling` | D3 tool under D1 | use `local-trusted` or do not request local data |
| `gaxis unreachable at …` | gaxis down / wrong port | start gaxis, check `health` |
| `tree conversion failed` | CLI missing / bad Newick | check `gaxis` on PATH, run `newick-to-table` manually |
| `tree_annotation … got 'x'` | invalid explicit annotation | use `auto/source/st/species/none` |
| `no AMR calls in run` | AMR step absent or all `NA` | check `<sample>/amr/amrfinderplus.tsv` |
| `recipe_input_missing` | composite input absent | check `tree_edges` / `nodes` / `edges` paths |
| lint errors | layout/font/overflow | read `<figure>/<id>/manifest.json` and `lint.issues`; do not hide |

Logs:

- gaxis MCP server: its stderr (start it under systemd or a terminal);
- bacmap: `gaxis upstream: ...` registration line and adapter warnings;
- per-render: `render.log` next to the generated script;
- composition: `composition-<hash>.json` and each panel `manifest.json`.

## 8. Security and data policy

- **Bearer auth is mandatory** for HTTP. There is no anonymous production mode.
- **Loopback by default.** The adapter resolves the hostname and rejects any address that is not
  loopback/private/link-local unless explicitly allowed.
- **Remote + D1 only.** Even with `BACMAP_GAXIS_ALLOW_REMOTE=1`, a remote endpoint is not used for
  D2–D4 profiles.
- **No implicit data widening.** The profile ceiling is set at launch; the adapter never raises it.
- **Paper code is untrusted.** It runs only through `reproduce_chart_code` in the sandbox
  (`podman` by default); cloning is not execution.
- **No cache in the adapter.** Reproduction and KB caching belong to gaxis, where the evidence
  (`image_id`, hashes, lint) is recorded.

## 9. Versioning and upgrades

bacmap pins gaxis by git revision:

```toml
gaxis = { git = "https://github.com/indexofire/gaxis.git", rev = "<commit>" }
```

Current contract: **v3.4**, **12 tools** plus three recipe resources. The generic adapter reads
`TOOL_SPECS`, so a new gaxis tool appears automatically after the pin is updated — but its data
class and the profile ceiling still decide visibility.

Upgrade checklist:

1. bump `rev` in bacmap's `pixi.toml`;
2. `pixi install`;
3. restart gaxis and bacmap;
4. run the three test commands in §3.3;
5. check the gaxis contract version in `docs/mcp-tools.md` and the bacmap adapter test count.

Do not compare grades across a rebuilt sandbox image; gaxis records `sandbox_report.image_id` for
exactly this reason.

## 10. Verification

```bash
# gaxis side: real HTTP server, auth, render, gating, adapter mapping
cd /path/to/gaxis
pixi run pytest -q tests/test_mcp.py tests/test_bacmap_upstream.py

# bacmap side: registration, tool count, tree-recipe selection
cd /path/to/bacmap
pixi run pytest -q tests/unit/test_gaxis_upstream.py
```

The gaxis tests assert:

- tool naming and `params` schema;
- D1/D3 registration gating and call-time rejection;
- JSON-string results and error mapping.

Tree-recipe selection and `tree_annotation` are covered by bacmap's
`tests/unit/test_gaxis_upstream.py`.

## 11. Current limits

- The generic adapter proxies **tools only**, not MCP resources or prompts.
- No Pi / DSH / Hermes adapter yet; they would use the same `GaxisClient` contract.
- Repository-bundled data discovery, OCR for scanned PDFs and table/SI parsing are still gaxis
  limitations; they affect paper-side tools, not the AMR export path.
- The composed AMR tool currently consumes `amrfinderplus.tsv` and cgMLST/Newick trees; other
  bacmap result types need their own narrow exporter.
- Composition is a rectangular grid; nested layouts/shared axes are not implemented.

## 12. Related pages

- [Tutorial 10: bacmap results → figure](tutorial/10-bacmap-export.md)
- [MCP tool reference](mcp-tools.md)
- [Two service flows](service-flows.md)
- [gbrain knowledge base](gbrain-integration.md)
