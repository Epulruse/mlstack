# mlstack

[English](README.md) / 中文

一套个人 ML 研究工作流，打包为 harness 原生插件，一条命令即可初始化。Agent 探索记录为**实验树（Experiment Tree）**的实验空间——实验节点构成的谱系 DAG——人类则在**分支决策点（Branch Decision Point）**上把握探索方向。工作流本身是 harness 中立的**协议基底（Protocol Substrate）**：纯协议文档加文件约定，任何 agent harness 都能凭一条指令*"读 `protocols/workflow.md` 并照做"*来驱动。插件只是可选的发现性糖衣，绝非前提。

- 词汇权威：[GLOSSARY.md](GLOSSARY.md)——术语须严格照用。
- 运行协议：[protocols/workflow.md](protocols/workflow.md)（入口文档）及 [`protocols/`](protocols/) 下的同级文档。
- 设计理由：[`protocols/`](protocols/) 下的协议文档是运行权威；规划沿革为内部留档（不随产品分发）。
- 打包与初始化规则：[protocols/packaging.md](protocols/packaging.md)。

本仓库既是 **mlstack 工具**（CLI + 权威模板），也是它自己的**自举（dogfood）实例**（根目录的 `protocols/`、`scripts/` 与 store 均由模板生成，并由同一套工作流驱动）。

## 快速上手——初始化项目

一条命令，直接从 git 仓库运行（需要 [uv](https://docs.astral.sh/uv/)；无 PyPI、无需安装）：

```
uvx --from git+https://github.com/Epulruse/mlstack mlstack init
```

- **仓库已公开。** 无需 git 凭据。本地 checkout 替代方案：`uvx --from <path-to-mlstack> mlstack init`。
- **幂等的「领养或新建」**：已有的 mlstack 项目会被领养，全新目录则新建脚手架。Init 绝不触碰既有用户代码。
- 创建可选的 uv `.venv` 并安装 PyYAML（`--no-venv` 跳过，`--with-viewer` 额外装 Textual），运行校验器，并打印各 harness 的安装命令。已有环境不改动。
- **Git 为可选项（`--git-init`）**：对非 git 目标，不带该标志的 init 会警告并打印确切命令；带上则执行 `git init -b main`，写入按种类区分的忽略规则，并做一次遵守这些规则的初始提交——**绝不推送**。`data/` 按种类拆分：身份文件（评分、切分、名册）入库，大语料被忽略并以哈希钉住。新增忽略规则不会把已入索引的文件移出暂存区——用 `git rm -r --cached .` 重建索引后重新提交。
- 完整形式：`mlstack init [TARGET] [--force] [--no-venv | --with-viewer] [--git-init] [--repo OWNER/REPO]`（`TARGET` 默认为当前目录）。

**Agent 内替代方案：** 安装插件（见下），然后运行 `/mlstack-init`——它会探索仓库、与你确认计划、执行 init、校验并汇报。

## 安装插件（按 harness）

仓库自带 marketplace（`.claude-plugin/marketplace.json`，marketplace 名 `mlstack`，插件源 `./`）。仓库**已公开**——基于 git 的安装无需凭据。

| Harness | 安装 |
|---|---|
| Claude Code | `claude plugin marketplace add Epulruse/mlstack` 然后 `claude plugin install mlstack@mlstack` |
| Codex CLI | `codex plugin marketplace add Epulruse/mlstack` 然后在 `/plugins` TUI 中安装/启用 |
| Qwen Code | `qwen extensions install Epulruse/mlstack:mlstack` |
| Gemini CLI | `gemini extensions install https://github.com/Epulruse/mlstack` |
| Antigravity CLI (`agy`) | `agy plugin install https://github.com/Epulruse/mlstack` |
| Grok Build (Cursor) | `grok plugin install Epulruse/mlstack --trust` |
| 广谱兜底（可编辑技能副本） | `npx skills add Epulruse/mlstack` |

注意：

- **每个 harness 只选一条路线。** 插件安装与 `npx skills add` 互斥——两个都装会让每个技能出现两份。
- Codex 没有非交互的 `plugin install` 子命令；请用 `/plugins` 浏览器。Grok 需要 `--trust`（不带时安装会警告并停止）。
- `npx skills` 需要 Node ≥ 22.20 与仓库访问；它复制可编辑的技能文件（用 `npx skills update` 手动更新）。
- 插件附带四个技能：`experiment-tree-workflow`（自包含工作流 bundle）、`mlstack-init`（agent 内初始化器）、`multi-model-consult`（门控的多模型咨询）、`experiment-methodology`（统管实验方法论）。安装插件**绝非必需**——见下文的基底保证。

**`multi-model-consult`** 并行询问多个模型以获取多元视角——实验结果解读、实验代码审计、或下一轮实验建议。它**严格门控**：只在明确请求时，或工作流可观察地卡住时（调试上限触顶、重复假设失败且无可行延续、或配额耗尽且无可行延续）运行。绝不常开、绝不按节点例行触发；其只读委托只产出**咨询性**输入——最终仍由人类在分支决策点（Branch Decision Point）拍板。它随**插件安装**附带，而非 `mlstack init`；没有它工作流照样完整可驱动。首次使用时会初始化一份持久化、可编辑的名册配置——**`.mlstack/consult.json`**（入库、无密钥）：agent 探测可用的 harness CLI，询问要咨询哪些 harness、哪些模型（一个 harness 可并行跑多个模型），验证可用性后写入配置；日后重新配置就是对该 JSON 的对话式编辑。模型选择**仅限单次调用**——咨询绝不修改被调用 harness 自身的配置；模型缺失或被静默替换时会响亮报错，而不是被顶替。

**`experiment-methodology`** 是每个实验周期的统管方法论——不设门控：缺口发现与维度/保护面（Protection Surface）声明、对照 Null（零效应参照）的比较形式（Comparison Form）、隔离控制与隔离级别（Isolation Level）、运行前冻结的预注册、执行卫生、归因、结论回写。其通用参考在 `mlstack init` 后以项目本地形式存于 **`protocols/methodology/`**（`SKILL.md`、`PRIORS.md`、`NULLS.md`、`PROTOCOL.md`）——可离线检索与驱动；插件 bundle 仍是分发源。项目事实（效应量历史、维度与保护面、单元层级、部署阈值、已检验先验）存于由 `mlstack init` 脚手架生成、orient 时读取的根 **`PROJECT.md`**。它**零 schema 变更**——预注册活在假设/推导散文、自由超参与冻结门（Gate）中——且工作流无需插件安装即可完整驱动：init 之后方法论参考就是普通项目文件。

## 日常使用

- **驱动工作流：** 读 [`protocols/workflow.md`](protocols/workflow.md) 并照做。循环、角色（Roles）、分支决策点（Branch Decision Points）与运行配额（Run Allowances）都在那里；store/contract/viewer/packaging 细节按引用从同级文档取。
- **试跑与恢复：** `mlstack doctor --smoke <config.yaml>` 在树外检查可信的运行契约；`mlstack run <node-id>` 执行获批节点，`mlstack seal <node-id>` 将持久回执封存在节点旁；`mlstack resume --json` 给出待关联的回执，不重跑、不改 YAML。也可用 `python scripts/run_workflow.py …`。见[本地运行工具](protocols/contract.md#optional-local-runner)。
- **查看器（Viewer）**（实验树的只读 TUI 透镜），在仓库根目录运行：

  ```
  .venv\Scripts\python.exe scripts\viewer.py
  ```

  POSIX：`.venv/bin/python scripts/viewer.py`。语言默认 auto（系统区域 `zh*` → 中文，否则英文）；用 `--lang {en,zh}` 覆盖。按 `g` 打开可拖动的浏览器谱系画布，按 `/` 查找节点，按 `v` 查看校验结果。分支决策发生在 agent 对话中，绝不在 Viewer 里。
- **校验器：** 激活仓库环境后运行 `python scripts/validate.py`——每次 store 写入后都要跑。退出码 0 = 无阻断性发现（Findings）；退出码 1 = 阻断（先修复再继续）。

## 仓库布局

```
mlstack/
├── src/mlstack/              # Python CLI (init, build) — hand-written
│   └── templates/            # CANONICAL source: protocols/, scripts/, seed/, skills/
├── skills/                   # GENERATED plugin bundles: experiment-tree-workflow/, mlstack-init/, multi-model-consult/, experiment-methodology/
├── plugin.json               # GENERATED — Agent Plugins v1 (Codex / Grok / Qwen native)
├── .claude-plugin/           # GENERATED — plugin.json + marketplace.json (Claude native; Codex/Grok compat; Qwen convert; agy import)
├── gemini-extension.json     # GENERATED — Gemini CLI extension
├── .antigravity-plugin/      # GENERATED — plugin.json (agy native)
├── AGENTS.md CLAUDE.md GLOSSARY.md   # GENERATED root dogfood instance
├── protocols/ scripts/       # GENERATED dogfood substrate
├── experiments/ comparisons/ decisions/ …   # dogfood store (skeleton generated; records agent-written)
└── tests/                    # hand-written stdlib-unittest suite
```

- **只编辑权威模板**（`src/mlstack/templates/`）。`mlstack build` 重新生成所有生成物——插件 bundle、清单、根 dogfood 实例——版本从 `pyproject.toml` 同步。
- **`mlstack build --check` 是漂移门**：若已提交的生成输出与模板产出不一致则失败。提交模板修改前（以及 CI 中）运行它。绝不手改生成文件。

## 基底保证

插件是可选的。全新 clone、**什么都不装**也能驱动完整工作流：`AGENTS.md` → *"读 `protocols/workflow.md` 并照做"*。关键路径上没有技能机制、没有自动触发、没有 harness 特有功能；所有状态都在仓库文件里。任何需要 harness 先安装才能工作的东西都不是基底。细节与已定规则：[protocols/packaging.md](protocols/packaging.md)。

## 开发

在仓库根目录（Windows cmd；POSIX 用 `.venv/bin/python`）：

```
uv venv .venv --python 3.14.3
uv pip install --python .venv\Scripts\python.exe -e ".[viewer]"
```

- **测试**（stdlib unittest）：`.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **重建** bundle + 清单 + dogfood 实例：`.venv\Scripts\mlstack.exe build`（或激活环境后 `mlstack build`）
- **漂移门：** `.venv\Scripts\mlstack.exe build --check`
- **依赖包络：stdlib + PyYAML + Textual——别无其他。** 校验器只用 stdlib + PyYAML；Textual 供 Viewer 使用。
- **不要往系统 Python 里 pip 装包**——它由 uv 托管且受 PEP-668 外部管理。所有安装都经 `uv` 进 `.venv`。
