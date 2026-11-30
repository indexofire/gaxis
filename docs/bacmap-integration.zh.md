# bacmap 集成

gaxis 既是独立 CLI，也是 **bacmap 内的图形服务**。bacmap 负责 run、样本、AMR 调用、分型和访问控制；
gaxis 负责把导出的表变成可投稿的图，以及生成这张图的独立脚本与 manifest。

本文完整说明边界：两个进程如何通信、工具如何暴露与门控、一个 bacmap run 如何变成 AMR 复合图、
哪些数据会跨边界，以及如何排查故障。实现分布在两处：

| 一侧 | 文件 | 职责 |
|---|---|---|
| gaxis（参考实现） | `integrations/bacmap_upstream_gaxis.py` | 通用 MCP 代理、命名、数据级别门控 |
| gaxis（参考实现） | `integrations/bacmap_export.py`、`integrations/bacmap_run_figure.py` | CSV 导出与宿主编排示例 |
| bacmap（实际安装） | `src/bacmap/interfaces/mcp/upstream/gaxis.py` | 已安装的通用适配器（`build_upstream`） |
| bacmap（实际安装） | `src/bacmap/interfaces/mcp/upstream/amr_figure.py` | 复合工具 `bacmap_chart_amr_summary` |

## 1. 两层，一个边界

```
┌──────────────────────────── bacmap ────────────────────────────┐
│ run results（组装、AMR、分型、cgMLST、summary）                 │
│        │                                                       │
│        ├── 通用适配器：bacmap_chart_<gaxis tool>                │
│        └── 复合工具：  bacmap_chart_amr_summary                │
│                         │ MCP client，JSON，Bearer 鉴权          │
└─────────────────────────┼──────────────────────────────────────┘
                          ▼
             gaxis MCP server（Streamable HTTP）
             ├─ 12 个工具（health、render、recipes、KB…）
             ├─ service 内核：spec → code → run → lint → manifest
             └─ podman 沙箱（论文代码）
```

**第一层：通用代理。** 每个可见的 gaxis 工具变成 `bacmap_chart_<name>`。它只做映射：没有论文逻辑、
没有图表逻辑、没有缓存。宿主可以直接调用 `describe_data_schema`、`render_chart_from_data`、
`render_figure_recipe`、KB 检索、论文 ingest 等，而无需 import gaxis。

**第二层：AMR 复合图。** `bacmap_chart_amr_summary` 是 bacmap 特有的编排：读取已完成的 run，导出
bacmap 已经算好的 AMR 调用，可选地把 cgMLST 树转表，然后**只调用一次** gaxis
`render_figure_recipe`。它不重跑 AMR 调用、组装、分型或 cgMLST。

两层共同的规则：**只有表和图的元数据跨边界**。原始 reads、数据库、样本访问控制和 run 状态都留在
bacmap。

## 2. 拓扑与启动顺序

- gaxis 是独立进程。bacmap 从不 import `gaxis.service` 或任何渲染器。
- 传输使用 **Streamable HTTP**，强制 Bearer 令牌。`stdio` 只用于本地调试，不是生产部署方式。
- 启动顺序无关。gaxis 未启动时适配器返回 JSON 错误，绝不能让 bacmap 的一轮交互崩溃。
- 适配器在进入 MCP SDK 前先做一次廉价 TCP 预检，因此“服务器没开”是立即可读的错误，而不是
  anyio task group 的异常。

## 3. 快速开始

### 3.1 启动 gaxis

```bash
export GAXIS_MCP_TOKEN="$(openssl rand -hex 24)"
pixi run gaxis-mcp --transport http --host 127.0.0.1 --port 8770
# endpoint: http://127.0.0.1:8770/mcp
```

`gaxis-mcp` 在没有令牌时会拒绝启动 HTTP。`health` 是只读的，可以安全轮询。

### 3.2 配置 bacmap

```bash
export BACMAP_GAXIS_URL="http://127.0.0.1:8770/mcp"
export BACMAP_GAXIS_TOKEN="$GAXIS_MCP_TOKEN"
```

| 变量 | 含义 |
|---|---|
| `BACMAP_GAXIS_URL` | gaxis MCP 端点。未设置 ⇒ 整个上游关闭，bacmap 行为与之前完全一致。 |
| `BACMAP_GAXIS_TOKEN` | Bearer 令牌，必须与 gaxis 的 `GAXIS_MCP_TOKEN` 一致。 |
| `BACMAP_GAXIS_ALLOW_REMOTE` | 设为 `1` 才允许非回环/私网端点；且只能用于上限为 D1 的 profile。 |

适配器默认只接受回环、私网或链路本地地址。公网端点除非同时满足
`BACMAP_GAXIS_ALLOW_REMOTE=1` **且** profile 上限为 D0–D1，否则会被忽略。

注册成功时 bacmap 日志会出现：

```
gaxis upstream: 7 tool(s) exposed at ceiling D1
```

数量取决于 profile：D1 为 7 个，D4 为 12 个；允许 D3 本地数据时再加
`bacmap_chart_amr_summary`。

### 3.3 冒烟测试

```bash
# 在 gaxis 仓库：真实 HTTP + 鉴权 + 渲染 + 门控
pixi run pytest -q tests/test_mcp.py tests/test_bacmap_upstream.py

# 在 bacmap 仓库：适配器注册与树 recipe 选择
pixi run pytest -q tests/unit/test_gaxis_upstream.py
```

## 4. 工具暴露与数据级别

gaxis 为每个工具声明 `data_class`。宿主据此决定模型**能否看见**该工具。

| gaxis 工具 | 级别 | 涉及内容 |
|---|---|---|
| `health` | D1 | 无 |
| `plan_chart_from_brief` | D1 | brief + KB |
| `search_chart_assets` | D1 | 论文语料库 |
| `get_chart_manifest` | D1 | 论文语料库 |
| `ingest_paper` | D1 | 论文来源（网络可选） |
| `reproduce_chart_code` | D1 | 沙箱中的论文代码 |
| `list_figure_recipes` | D1 | recipe 目录 |
| `describe_data_schema` | D3 | 本地用户表 |
| `render_chart_from_data` | D3 | 本地用户表 |
| `adapt_chart_code` | D3 | 本地用户表 + KB |
| `render_figure_recipe` | D3 | 本地用户表 |
| `compose_panels` | D3 | 已渲染的本地图 |

后果：

| bacmap profile | 上限 | 可见工具 |
|---|---|---|
| `cloud` | D1 | 7 个（上表 D1 行） |
| `local-trusted` | D4 | 全部 12 个 |
| `local-trusted` + AMR 工具 | D4 | 12 + `bacmap_chart_amr_summary` |

在 D1 profile 下，D3 工具**根本不会被注册**——模型看不到它们，直接调用也会在离开进程前被拒绝。
门控是双重的：

1. **注册时**——只注册不高于 profile 上限的工具；
2. **调用时**——`GaxisUpstream.call` 再次检查 spec。

两者都以 JSON 错误 fail closed。不要为了“只画一张本地表”而在运行时放宽 profile；用与数据级别匹配的
profile 启动 bacmap。

### 4.1 命名与 schema

- 注册名：`bacmap_chart_<gaxis tool name>`，例如
  `bacmap_chart_describe_data_schema`、`bacmap_chart_render_figure_recipe`。
- 每个 handler 接收一个 `params` 对象，符合 bacmap 的 legacy 工具约定：
  `{"params": {...}}`；生成的 pydantic 模型在 `$defs` 中提供 MCP JSON Schema。
- 描述前缀为 `[gaxis/<data class>]`，让模型看到数据边界。
- MCP **资源**（`gaxis://recipes/catalog*`）不会被代理；通用适配器只暴露工具。需要目录时使用
  `list_figure_recipes` 或 CLI。

## 5. AMR 复合工具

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

只有同时满足以下条件才注册：

1. profile 允许 D3 数据；
2. 设置了 `BACMAP_GAXIS_URL`；
3. 端点是回环/私网（或显式允许远程且为 D1）。

### 5.1 从 run 读取什么

```
<BACMAP_HOME>/results/runs/<run_id>/
  <sample>/amr/amrfinderplus.tsv          # Element symbol + Class
  <sample>/report/<sample>_summary.json   # species、serotype、MLST st
  cgmlst/<scheme>/core.treefile            # 可选
```

导出：

```csv
# amr_long.csv
sample,gene,gene_class
24CPE1001,erm(Q),LINCO/SAMIDE/MACROLIDE/STREPTOGRAMIN
...
```

有树时再导出 metadata：

```csv
sample,species,serotype,st
24CPE1001,Clostridium_perfringens,N/A,887
...
```

树通过 **gaxis CLI**（`newick-to-table --metadata`）转换，不在 bacmap 内重新实现。类似
`24CPE1001___10_` 的 chewBBACA 重复后缀会在 join 前由 gaxis 归一化；匹配不到 metadata 的 tip 保持
无注释。

### 5.2 Recipe 选择

| run 内容 / 请求 | recipe | 布局 |
|---|---|---|
| 无树 | `amr-summary` | 1×2：网络 + 基因流行率 |
| 外部 `tree_edges_path` | `amr-tree-summary` | 2×2：网络 + 树（`amr_class`）+ 基因/类别；`tree_annotation` 只用于自动发现的树 |
| cgMLST + `source` 有差异 | `amr-tree-source-summary` | 2×2：树按 source 着色 |
| cgMLST + `st` 有差异 | `amr-tree-st-summary` | 2×2：树按 MLST ST 着色 |
| cgMLST + 其他 metadata | `amr-tree-metadata-summary` | 2×2：树按 species 着色 |
| cgMLST + 无 summary | `amr-sample-tree-summary` | 2×2：无注释树 |
| `tree_annotation="none"` | `amr-sample-tree-summary` | 即使有 metadata 也画无注释树 |
| `tree_annotation="species"` / `"st"` / `"source"` | 对应 recipe | 显式选择，带校验 |

`auto` 选择**确实有差异**的最丰富列（忽略 `NA`、`N/A`、`-`、`UNKNOWN`）：
`source` > `st` > `species`。显式选择会校验 metadata 的列和值；非法值返回可读错误，而不是静默回退。

`amr_class` 来自 gaxis 的 AMR 分析，不来自树。树按 species/ST/source 着色时，网络与流行率面板仍使用
AMR class 调色板；树图例会显示实际列名（`st`、`source` 等）。

### 5.3 输出

默认输出根目录：`BACMAP_HOME/results/figures/<run_id>/`。

```
<out_dir>/
  export/amr_long.csv
  tree/metadata.csv
  tree/<run>/tree_edges.csv
  figure/composition-<hash>.pdf
  figure/composition-<hash>.png
  figure/composition-<hash>.json        # CompositionManifest
  figure/panels/<figure-id>/figure.py   # 独立脚本，不 import gaxis
  figure/panels/<figure-id>/manifest.json
```

工具返回 JSON 字符串：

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

每个面板都有自己的 `figure.py`/`figure.R`、`manifest.json`、`data.sha256` 与 `code_sha256`；
composition manifest 把面板串起来。交付物是整个目录，而不是单独一张 PNG。

### 5.4 Web AI 助手

内置 Web 助手（pydantic-ai）现在通过 `_GaxisChatTooling` 注册与 MCP 适配器同名
（`bacmap_chart_*`）的 gaxis 工具：

- 设置 `BACMAP_GAXIS_URL` 后，所有角色都可用 D1 gaxis 工具；
- D3 工具（`render_chart_from_data`、`render_figure_recipe`、`compose_panels` 等）要求可信角色
  （`can_read_all`）且上限 ≥ D3；
- `bacmap_chart_amr_summary` 还会校验非管理员操作者是否拥有该 run；
- `ingest_paper` 与 `reproduce_chart_code` 故意**不**在聊天中注册：它们是长时网络/沙箱任务，
  应走 plan/task 审批。

因此助手可以处理“给 run X 画 AMR 总结图”这类请求。渲染成功还会发出
`bacmap.figure_ref` AG-UI 事件并持久化为聊天卡片：卡片预览 PNG，并通过按 session + run 限定的
只读端点链接 PNG/PDF；文件只在 `results/figures/<run_id>` 下解析，且再次校验 run 归属。
CSV/TSV 附件按聊天会话上传；模型只看到 `attachment:<id>`，工具层把 token 解析为会话拥有的文件，
并拒绝其他任何 `data_path`。通用渲染结果会复制到会话 artifact 目录，因此图卡走会话级只读路由，
而不是 run 级路由。

### 5.5 显式逃生阀（必须配置，绝不静默）

两项高风险能力只能通过显式配置开启：

**云端 LLM 使用 D3。** 在 bacmap `config.toml`：

```toml
[llm.data_policy]
cloud_max_data_class = "D3"
cloud_allow_d3 = true
```

`cloud_allow_d3` 只放开 D3；D4 仍需调试双开关
（`BACMAP_DEBUG=1` + `BACMAP_DEBUG_ALLOW_CLOUD_D4=1`）。开启后序列/比对级数据会发送到云端模型，
无法撤回。

**聊天使用任意本地路径。** 在 `config.toml`：

```toml
[web.chat.builtin]
allow_arbitrary_paths = true
```

这允许可信角色给 gaxis 传绝对 `data_path` / `schema_path` / `input` 路径，而不是
`attachment:<id>`。仅在以下条件同时满足时生效：

- 操作者具有 `can_read_all`（admin/analyst）；
- LLM 端点不是 `cloud`（除非开启调试双开关）；
- bacmap 处于 debug 模式，或未启用 Web 鉴权（单用户本地安装）。

相对路径始终拒绝。附件仍是默认且更安全的路径。

长任务不会作为聊天工具直接调用。`ingest_paper` / `reproduce_chart_code` 由 `research` 计划承载
（`analysis: "gaxis"`、`gaxis_action: "ingest" | "reproduce"`）：用户在控制台确认计划后，任务在
后台调用 gaxis MCP，并把结果写入任务时间线。

### 5.5 等价的手动 MCP 调用

复合工具只是方便，不是魔法。同样结果可以显式完成：

```bash
# 1) 导出（宿主侧参考实现）
python integrations/bacmap_export.py \
  --run-dir ~/.local/share/bacmap/results/runs/<run_id> \
  --out /tmp/bacmap-export

# 2) 通过 MCP 渲染 recipe
pixi run gaxis recipe render amr-summary \
  --data /tmp/bacmap-export/amr_long.csv --run-analysis \
  --min-prevalence 0.3 --min-support 2 \
  --out /tmp/bacmap-figure
```

有树时先转换 Newick，再作为 `tree_edges` 传入：

```bash
pixi run gaxis analysis run newick-to-table \
  --input cgmlst/cpe/core.treefile --metadata metadata.csv --out /tmp/tree

pixi run gaxis recipe render amr-tree-st-summary \
  --data /tmp/bacmap-export/amr_long.csv --run-analysis \
  --table tree_edges=/tmp/tree/<run>/tree_edges.csv \
  --out /tmp/bacmap-figure
```

## 6. 数据契约

### 6.1 AMR 长表

| 列 | 必需 | 含义 |
|---|---|---|
| `sample` | 是 | bacmap 样本 id |
| `gene` | 是 | 观测到的 AMR element symbol |
| `gene_class` | 否 | AMR 类别；缺省为 `unclassified` |

每个样本每个观测基因一行。导出器会去掉重复调用和 `NA`。这与
`gaxis analysis run amr-cooccurrence` 使用同一契约。

### 6.2 树 metadata

| 列 | 含义 |
|---|---|
| `sample` / `tip` | tip 名；chewBBACA 后缀会被归一化 |
| `species` | 物种判定 |
| `serotype` | 有血清型的物种使用 |
| `st` | MLST sequence type |
| `source` | 可选宿主元数据（食品、宿主、环境…） |

未知值必须是 `NA`、`N/A`、`-` 或空；它们不会被当作“有差异”的类别。有 metadata 但无差异时仍可出图，
`auto` 会回退到 species。

### 6.3 不导出的内容

- 原始 reads 与组装；
- bacmap 数据库或样本 ACL；
- 每样本 QC 表（除非某个 recipe 明确需要）。

如果未来图形需要新表，增加一个窄导出器和对应 recipe；不要把 run 目录整体传给 gaxis。

## 7. 错误处理与排查

通用工具保留 gaxis 的稳定错误码：

```json
{"error": "...", "code": "unknown_column", "message": "...", "hint": "available columns: [...]"}
```

| 症状 | 原因 | 处理 |
|---|---|---|
| 没有 `bacmap_chart_*` 工具 | 未设置 `BACMAP_GAXIS_URL` | 设置 URL/token，重启 bacmap |
| 设置公网 URL 后工具消失 | 公网端点被拒绝 | 用回环/私网，或 `BACMAP_GAXIS_ALLOW_REMOTE=1` 且仅 D1 |
| HTTP 401 | 令牌不一致 | 两侧使用同一个 `GAXIS_MCP_TOKEN` |
| `above the profile ceiling` | D1 profile 调 D3 工具 | 用 `local-trusted`，或不要请求本地数据 |
| `gaxis unreachable at …` | gaxis 未启动 / 端口错误 | 启动 gaxis，检查 `health` |
| `tree conversion failed` | CLI 缺失 / Newick 非法 | 确认 `gaxis` 在 PATH，手动跑 `newick-to-table` |
| `tree_annotation … got 'x'` | 显式注释值非法 | 使用 `auto/source/st/species/none` |
| `no AMR calls in run` | 没有 AMR 步骤或全为 `NA` | 检查 `<sample>/amr/amrfinderplus.tsv` |
| `recipe_input_missing` | 复合输入缺失 | 检查 `tree_edges` / `nodes` / `edges` 路径 |
| lint errors | 排版/字号/溢出 | 读 `<figure>/<id>/manifest.json` 的 `lint.issues`，不要隐藏 |

日志：

- gaxis MCP server：其 stderr（用 systemd 或终端启动）；
- bacmap：`gaxis upstream: ...` 注册行与适配器警告；
- 单次渲染：生成脚本旁的 `render.log`；
- 合成：`composition-<hash>.json` 与各面板 `manifest.json`。

## 8. 安全与数据策略

- **HTTP Bearer 鉴权强制**；没有匿名生产模式。
- **默认只绑回环。** 适配器解析主机名，拒绝任何非回环/私网/链路本地地址，除非显式放行。
- **远程仅限 D1。** 即使设置 `BACMAP_GAXIS_ALLOW_REMOTE=1`，D2–D4 profile 也不会使用远程端点。
- **不隐式放宽数据级别。** profile 上限在启动时确定；适配器永远不会提高它。
- **论文代码不可信。** 只通过 `reproduce_chart_code` 在沙箱（默认 podman）中运行；clone 不等于执行。
- **适配器不缓存。** 复现与 KB 缓存属于 gaxis，因为证据（`image_id`、hash、lint）记录在那里。

## 9. 版本与升级

bacmap 用 git revision 固定 gaxis：

```toml
gaxis = { git = "https://github.com/indexofire/gaxis.git", rev = "<commit>" }
```

当前契约：**v3.4**，**12 个工具**加三个 recipe 资源。通用适配器读取 `TOOL_SPECS`，因此更新 pin 后
新工具会自动出现——但数据级别与 profile 上限仍决定可见性。

升级清单：

1. 修改 bacmap `pixi.toml` 的 `rev`；
2. `pixi install`；
3. 重启 gaxis 与 bacmap；
4. 运行 §3.3 的三条测试命令；
5. 核对 `docs/mcp-tools.md` 的契约版本与 bacmap 适配器测试数量。

不要在重建沙箱镜像后比较旧分数；gaxis 记录 `sandbox_report.image_id` 正是为了这个原因。

## 10. 验证

```bash
# gaxis 侧：真实 HTTP server、鉴权、渲染、门控、适配器映射
cd /path/to/gaxis
pixi run pytest -q tests/test_mcp.py tests/test_bacmap_upstream.py

# bacmap 侧：注册、工具数量、树 recipe 选择
cd /path/to/bacmap
pixi run pytest -q tests/unit/test_gaxis_upstream.py
```

gaxis 测试覆盖：

- 工具命名与 `params` schema；
- D1/D3 注册门控与调用期拒绝；
- JSON 字符串结果与错误映射。

树 recipe 选择与 `tree_annotation` 由 bacmap 的 `tests/unit/test_gaxis_upstream.py` 覆盖。

## 11. 当前限制

- 通用适配器只代理**工具**，不代理 MCP resources / prompts。
- 尚无 Pi / DSH / Hermes 适配器；它们可以复用同一 `GaxisClient` 契约。
- 仓库自带数据发现、扫描 PDF OCR、表格/补充材料解析仍是 gaxis 的限制；影响论文侧工具，不影响
  AMR 导出路径。
- 复合 AMR 工具目前只消费 `amrfinderplus.tsv` 与 cgMLST/Newick 树；其他 bacmap 结果类型需要自己的
  窄导出器。
- 合成为矩形网格；嵌套布局/共享轴尚未实现。

## 12. 相关页面

- [教程 10：bacmap 结果 → 图形](tutorial/10-bacmap-export.zh.md)
- [MCP 工具参考](mcp-tools.zh.md)
- [两条服务流程](service-flows.zh.md)
- [gbrain 知识库](gbrain-integration.zh.md)
