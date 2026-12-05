"""UI localization for the read-only Experiment Tree Viewer (spec §9).

Language is an OPTION, not a fork of the code: every viewer chrome string lives
in CATALOG (key -> {'en': ..., 'zh': ...}) and is rendered through a small
translator built by make_t(lang). Store content (hypothesis/analysis/verdict/
title), validator Finding.rule/detail diagnostics, and machine enums (status,
derived kind, metric keys, node ids, seed_semantics) are NEVER translated —
only the chrome around them.

Supported languages: SUPPORTED = ('en', 'zh'). detect_lang() resolves the
system locale with stdlib only (Windows + POSIX); resolve_lang(None) -> auto.

Dependency envelope: stdlib only.
"""

from __future__ import annotations

import locale
import os

SUPPORTED = ("en", "zh")


def _lang_from_name(name: str) -> str:
    """Map a locale name to a supported language.

    POSIX names look like 'zh_CN' / 'en_US.UTF-8' / 'zh-Hans-CN'; Windows
    locale.getlocale() yields display names like 'Chinese (Simplified)_China'.
    Take the leading language token and recognize Chinese ('zh*' or the
    Windows display word 'chinese'); everything else resolves to 'en'.
    """
    token = (name or "").strip().lower()
    for sep in ("_", ".", "-", "@", " "):
        token = token.split(sep, 1)[0]
    if token.startswith("zh") or token == "chinese":
        return "zh"
    return "en"


def detect_lang() -> str:
    """Resolve the UI language from the system locale (stdlib only).

    Primary source: locale.getlocale() (LC_CTYPE). On POSIX this is usually
    (None, None) until setlocale is called, so fall back to the LC_ALL /
    LC_CTYPE / LANG environment variables. On Windows it returns the user
    default display name, normalized by _lang_from_name. Anything not Chinese
    resolves to 'en'.
    """
    name = ""
    try:
        loc = locale.getlocale()
        name = (loc[0] or "") if loc else ""
    except (ValueError, TypeError, locale.Error):
        name = ""
    if not name or name.upper() in ("C", "POSIX"):
        for var in ("LC_ALL", "LC_CTYPE", "LANG"):
            val = os.environ.get(var)
            if val:
                name = val
                break
    return _lang_from_name(name)


def resolve_lang(lang: str | None) -> str:
    """None -> auto-detect; an explicit unsupported language raises ValueError."""
    if lang is None:
        return detect_lang()
    if lang not in SUPPORTED:
        raise ValueError(
            f"unsupported language {lang!r}; supported: {', '.join(SUPPORTED)}")
    return lang


# key -> {'en': ..., 'zh': ...}. Values are str.format templates; {placeholders}
# are filled by the caller. Machine identifiers passed in (ids, metric keys,
# enums, file names, exception text) are inserted verbatim, never translated.
CATALOG: dict[str, dict[str, str]] = {
    # --- findings banner -----------------------------------------------------
    "banner.refresh": {
        "en": "refresh {ms} ms",
        "zh": "刷新 {ms} ms",
    },
    "banner.launch": {
        "en": "launch scan {ms} ms",
        "zh": "启动扫描 {ms} ms",
    },
    "banner.summary": {
        "en": "{head} · {nodes} nodes · {comparisons} comparisons · fold {fold} · read-only lens\n",
        "zh": "{head} · {nodes} 个节点 · {comparisons} 条比较 · 折叠 {fold} · 只读视图\n",
    },
    "fold_on": {"en": "ON", "zh": "开"},
    "fold_off": {"en": "OFF", "zh": "关"},
    "banner.validator_failed": {
        "en": "⚠ validator scan failed: {error}\n",
        "zh": "⚠ 校验器扫描失败：{error}\n",
    },
    "banner.blocking": {
        "en": "⚠ BLOCKING FINDINGS ({n}) — workflow loop halted until "
              "repaired; the Viewer still renders\n",
        "zh": "⚠ 阻断（blocking）发现（{n}）— 工作流循环暂停直至修复；查看器仍照常渲染\n",
    },
    "banner.advisory": {
        "en": "ADVISORY FINDINGS ({n}) — surfaced at the next "
              "Branch Decision Point, never blocking\n",
        "zh": "建议（advisory）发现（{n}）— 在下一个分支决策点（Branch Decision Point）呈现，从不阻断\n",
    },
    "banner.more_findings": {
        "en": "  … +{n} more (v to inspect)\n",
        "zh": "  … 另有 {n} 条（按 v 查看）\n",
    },
    "banner.none": {
        "en": "findings: none reported by the validator\n",
        "zh": "发现：校验器未报告任何问题\n",
    },
    "banner.unreadable": {
        "en": "⚠ unreadable record {label}: {error}\n",
        "zh": "⚠ 记录不可读 {label}：{error}\n",
    },
    "banner.more_unreadable": {
        "en": "  … +{n} more unreadable records\n",
        "zh": "  … 另有 {n} 条不可读记录\n",
    },
    "error.missing_file": {
        "en": "missing {file}",
        "zh": "缺少 {file}",
    },
    # --- topology header -----------------------------------------------------
    "topo.header": {"en": "TOPOLOGY  ", "zh": "拓扑  "},
    "topo.longest": {
        "en": "longest path ({n}): ",
        "zh": "最长路径（{n}）：",
    },
    "topo.no_nodes": {"en": "no nodes", "zh": "无节点"},
    "topo.fold": {
        "en": "  · fold {fold}",
        "zh": "  · 折叠 {fold}",
    },
    # --- folded topology rows ------------------------------------------------
    "fold.axis_warn": {"en": " ⚠axis={axes}", "zh": " ⚠轴={axes}"},
    "fold.rep_summary": {
        "en": " +{n} rep [{lo}–{hi}]{warn}",
        "zh": " +{n} 重复 [{lo}–{hi}]{warn}",
    },
    "fold.rep_count": {"en": " +{n} rep", "zh": " +{n} 重复"},
    "fold.independent": {
        "en": " ({n} independent)",
        "zh": "（{n} 个独立）",
    },
    # --- ancestry breadcrumb -------------------------------------------------
    "crumb.header": {"en": "ANCESTRY  ", "zh": "祖先路径  "},
    "crumb.depth": {"en": "depth {d}  ", "zh": "深度 {d}  "},
    "crumb.on_longest": {
        "en": "★ on longest path  ",
        "zh": "★ 位于最长路径  ",
    },
    "crumb.merge_paths": {
        "en": "\n({n} derivation paths — merge)",
        "zh": "\n（{n} 条派生路径 — 合并）",
    },
    # --- node detail ---------------------------------------------------------
    "detail.status": {"en": "status ", "zh": "状态 "},
    "detail.kind_seed": {
        "en": "   kind {kind} (derived)   seed {seed} [{sem}]\n",
        "zh": "   类型 {kind}（派生）   种子 {seed} [{sem}]\n",
    },
    "detail.identity_undeclared": {
        "en": "⚠ identity undeclared — no data.dataset ref; unranked, "
              "outside every Comparable Set\n",
        "zh": "⚠ 身份未声明（identity undeclared）— 无 data.dataset 引用；未排名，"
              "不在任何可比集（Comparable Set）内\n",
    },
    "detail.data_identity": {
        "en": "data identity {id}\n",
        "zh": "数据身份（Data Identity） {id}\n",
    },
    "detail.superseded": {
        "en": "⚠ identity superseded by {latest} (derived from registry "
              "supersedes) — stale, never rewritten\n",
        "zh": "⚠ 身份已被 {latest} 取代（由注册表 supersedes 派生）— 已过期，绝不重写\n",
    },
    "detail.primary": {
        "en": "primary {name} ({direction}) = ",
        "zh": "主指标（Primary Metric） {name}（{direction}）= ",
    },
    "detail.missing_primary": {
        "en": "— (missing primary key: done, unranked, advisory)\n",
        "zh": "—（缺少主指标键：状态 done，未排名，建议（advisory））\n",
    },
    "detail.dirty": {
        "en": "  DIRTY + {patch}{missing}\n",
        "zh": "  脏工作区（DIRTY） + {patch}{missing}\n",
    },
    "detail.patch_missing": {"en": " (MISSING)", "zh": "（缺失）"},
    "detail.clean": {"en": "  clean\n", "zh": "  干净\n"},
    "detail.fingerprint_twin": {
        "en": "⚠ fingerprint twin of {others} — advisory, surfaced not refused\n",
        "zh": "⚠ 与 {others} 指纹相同（fingerprint twin）— 建议（advisory）级，仅呈现不拒绝\n",
    },
    "detail.hypothesis_header": {
        "en": "\nHYPOTHESIS\n",
        "zh": "\n假设（Hypothesis）\n",
    },
    "detail.derivation_header": {
        "en": "\nDERIVATION\n",
        "zh": "\n派生（Derivation）\n",
    },
    "detail.frozen_config_header": {
        "en": "\nFROZEN CONFIG (as authored)\n",
        "zh": "\n冻结配置（Frozen Config，原文）\n",
    },
    "detail.config_diff_header": {
        "en": "\nCONFIG DIFF vs {parent}",
        "zh": "\n配置差异 vs {parent}",
    },
    "detail.diff_omitted": {
        "en": "  (hypothesis/parents omitted — always differ)\n",
        "zh": "  （hypothesis/parents 已省略 — 必然不同）\n",
    },
    "detail.diff_identical": {
        "en": "  (execution-relevant config identical)\n",
        "zh": "  （执行相关配置完全一致）\n",
    },
    "detail.multi_parent": {
        "en": "  (multi-parent: influence, not inheritance)\n",
        "zh": "  （多父节点：影响关系，非配置继承）\n",
    },
    "detail.metrics_header": {"en": "\nMETRICS\n", "zh": "\n指标\n"},
    "detail.no_metrics": {
        "en": "  (none — no metrics.json was written)\n",
        "zh": "  （无 — 未写入 metrics.json）\n",
    },
    "detail.primary_mark": {"en": " ◀ primary", "zh": " ◀ 主指标"},
    "detail.axis_declared": {
        "en": "      Uncertainty Axis: {axis} (declared)\n",
        "zh": "      不确定性轴（Uncertainty Axis）：{axis}（已声明）\n",
    },
    "detail.axis_undeclared": {
        "en": "      ⚠ axis undeclared — no matching uncertainty_axes "
              "entry (never suffix-guessed)\n",
        "zh": "      ⚠ 轴未声明（axis undeclared）— 无匹配的 uncertainty_axes 条目（绝不按后缀猜测）\n",
    },
    "detail.support_count": {
        "en": "      (support count — explains — gaps)\n",
        "zh": "      （支持计数 — 解释 — 空缺）\n",
    },
    "detail.gate_breach": {
        "en": "  ⚠ gate breach — run is still done; threshold stays frozen\n",
        "zh": "  ⚠ 门槛（Gate）失守 — 运行仍为 done；阈值保持冻结\n",
    },
    "detail.analysis_header": {"en": "\nANALYSIS\n", "zh": "\n分析\n"},
    "detail.run_output_header": {
        "en": "\nRUN OUTPUT (lazy-loaded from gitignored runs/)\n",
        "zh": "\n运行输出（从 gitignore 的 runs/ 懒加载）\n",
    },
    "detail.runlog_unreadable": {
        "en": "  run.log unreadable: {error}\n",
        "zh": "  run.log 不可读：{error}\n",
    },
    "detail.runlog_absent": {
        "en": "  run.log: (absent)\n",
        "zh": "  run.log：（缺失）\n",
    },
    "detail.stderr": {"en": "  stderr: ", "zh": "  stderr："},
    "detail.artifacts": {
        "en": "  artifacts/: {names}\n",
        "zh": "  artifacts/：{names}\n",
    },
    "detail.artifacts_empty": {"en": "(empty)", "zh": "（空）"},
    "detail.artifacts_absent": {
        "en": "  artifacts/: (no directory)\n",
        "zh": "  artifacts/：（无目录）\n",
    },
    "detail.metrics_json": {
        "en": "  metrics.json (authority): {n} keys\n",
        "zh": "  metrics.json（权威）：{n} 个键\n",
    },
    "detail.metrics_drift": {
        "en": "  ⚠ differs from node record copy: {keys}\n",
        "zh": "  ⚠ 与节点记录副本不一致：{keys}\n",
    },
    "detail.metrics_unreadable": {
        "en": "  ⚠ metrics.json unreadable: {error}\n",
        "zh": "  ⚠ metrics.json 不可读：{error}\n",
    },
    "detail.metrics_absent": {
        "en": "  metrics.json: (absent)\n",
        "zh": "  metrics.json：（缺失）\n",
    },
    # --- tree markers --------------------------------------------------------
    "tree.marker_id": {"en": " ⚠id", "zh": " ⚠身份"},
    "tree.marker_gate": {"en": " ⚠gate", "zh": " ⚠门槛"},
    # --- current best --------------------------------------------------------
    "best.none": {
        "en": "current best: none — no ranked Comparable Set ",
        "zh": "当前最佳（current best）：无 — 没有已排名的可比集（Comparable Set） ",
    },
    "best.none_hint": {
        "en": "(needs data.dataset identity + recorded primary value + status done)",
        "zh": "（需要 data.dataset 身份 + 已记录的主指标值 + 状态 done）",
    },
    "best.label": {"en": "current best ", "zh": "当前最佳（current best） "},
    "best.set": {
        "en": " {value} · Comparable Set = ",
        "zh": " {value} · 可比集（Comparable Set）= ",
    },
    "best.direction": {
        "en": " ({direction}) on ",
        "zh": "（{direction}）于 ",
    },
    "best.status": {
        "en": ", status done, {n} nodes",
        "zh": "，状态 done，{n} 个节点",
    },
    "best.gate_breached": {
        "en": "  ⚠ gate breached (derived; ranking unchanged)",
        "zh": "  ⚠ 门槛（Gate）失守（派生；排名不变）",
    },
    # --- comparison screen ---------------------------------------------------
    "cmp.header": {
        "en": "COMPARISONS — agent-authored records; all arithmetic below is "
              "DERIVED from the sample's node records\n",
        "zh": "比较 — 由 agent 撰写的记录；以下所有算术均由样本的节点记录派生\n",
    },
    "cmp.head_mismatch": {
        "en": "⚠ DATA IDENTITY MISMATCH in table: {ids} — cross-identity "
              "numbers are not comparable (never refused)\n",
        "zh": "⚠ 表中数据身份（Data Identity）不一致：{ids} — 跨身份数值不可比较（从不拒绝）\n",
    },
    "cmp.head_undeclared": {
        "en": "⚠ identity undeclared on {n} node(s): {ids} — unranked\n",
        "zh": "⚠ {n} 个节点身份未声明（identity undeclared）：{ids} — 未排名\n",
    },
    "cmp.head_primaries": {
        "en": "⚠ DIFFERENT PRIMARY DECLARATIONS: {keys} — no single-axis "
              "'better' verdict is issued\n",
        "zh": "⚠ 主指标（Primary Metric）声明不同：{keys} — 不给出单轴“优劣”结论\n",
    },
    "cmp.columns_note": {
        "en": "columns = exactly-equal metric keys only; — = key absent "
              "(see *.n / *.groups support counts), never substituted from another panel\n",
        "zh": "列 = 仅完全相同的指标键；— = 键缺失（参见 *.n / *.groups 支持计数），绝不用其他面板的值替代\n",
    },
    "cmp.col_node": {"en": "node", "zh": "节点"},
    "cmp.col_st": {"en": "st", "zh": "状态"},
    "cmp.col_kind": {"en": "kind", "zh": "类型"},
    "cmp.col_identity": {"en": "identity", "zh": "身份"},
    "cmp.col_parents": {"en": "parents", "zh": "父节点"},
    "cmp.cell_undeclared": {"en": "⚠ undeclared", "zh": "⚠ 未声明"},
    "cmp.empty": {
        "en": "no comparison records under comparisons/\n",
        "zh": "comparisons/ 下无比较记录\n",
    },
    "cmp.claim": {"en": "claim: {claim}", "zh": "声明（claim）：{claim}"},
    "cmp.claim_authority": {
        "en": "  (recorded claim — the authority)\n",
        "zh": "  （已记录的声明 — 权威）\n",
    },
    "cmp.sample_sizes": {
        "en": "sample sizes: {sizes}\n",
        "zh": "样本量：{sizes}\n",
    },
    "cmp.body_mismatch": {
        "en": "⚠ DATA IDENTITY MISMATCH: {ids} — not ranked against each other\n",
        "zh": "⚠ 数据身份（Data Identity）不一致：{ids} — 彼此不排名\n",
    },
    "cmp.body_undeclared": {
        "en": "⚠ identity undeclared: {ids} — comparability not established\n",
        "zh": "⚠ 身份未声明（identity undeclared）：{ids} — 可比性未确立\n",
    },
    "cmp.body_primaries": {
        "en": "⚠ DIFFERENT PRIMARY DECLARATIONS: {keys} — side by side only, "
              "no single-axis verdict\n",
        "zh": "⚠ 主指标（Primary Metric）声明不同：{keys} — 仅并列展示，无单轴结论\n",
    },
    "cmp.question": {"en": "question: ", "zh": "问题："},
    "cmp.evidence_header": {
        "en": "\n  per-sample evidence (every value + mean + range — derived)\n",
        "zh": "\n  逐样本证据（每个值 + 均值 + 极差 — 派生）\n",
    },
    "cmp.agg_line": {
        "en": "  {nid:<24} {vals}   mean {mean}  range {lo}–{hi} ({range})  "
              "n={n} ({ind} independent init)\n",
        "zh": "  {nid:<24} {vals}   均值 {mean}  极差 {lo}–{hi}（{range}）  "
              "n={n}（{ind} 个独立 init）\n",
    },
    "cmp.excluded": {
        "en": "      excluded from variance: {ids} (seed_semantics != init)\n",
        "zh": "      方差计算中排除：{ids}（seed_semantics != init）\n",
    },
    "cmp.delta_header": {
        "en": "\n  Δ vs {ref} — forest-plot analogue, | = zero\n",
        "zh": "\n  Δ vs {ref} — 森林图类比，| = 零\n",
    },
    "cmp.range_na": {
        "en": "range test n/a (init n={a} vs {b})",
        "zh": "极差检验不适用（init n={a} vs {b}）",
    },
    "cmp.beats_range": {"en": "beats range", "zh": "超出范围（beats range）"},
    "cmp.inside_range": {"en": "inside range", "zh": "在范围内"},
    "cmp.derived_authority": {
        "en": " [derived — recorded claim stays authority]",
        "zh": "［派生 — 已记录的声明仍为权威］",
    },
    "cmp.verdict": {"en": "\nverdict: ", "zh": "\n判定（verdict）："},
    "cmp.decisions": {"en": "decisions: ", "zh": "决策（decisions）："},
    # --- app chrome / bindings ----------------------------------------------
    "app.title": {
        "en": "Experiment Tree Viewer — read-only lens",
        "zh": "实验树查看器 — 只读视图",
    },
    "app.tree_root": {
        "en": "Experiment Tree",
        "zh": "实验树（Experiment Tree）",
    },
    "app.no_nodes": {
        "en": "No experiment nodes under {path}\n",
        "zh": "{path} 下无实验节点\n",
    },
    "bind.lineage": {"en": "lineage focus", "zh": "谱系聚焦"},
    "bind.refresh": {"en": "refresh", "zh": "刷新"},
    "bind.fold": {"en": "fold/unfold", "zh": "折叠/展开"},
    "bind.comparisons": {"en": "comparisons", "zh": "比较"},
    "bind.quit": {"en": "quit", "zh": "退出"},
    "bind.back": {"en": "back", "zh": "返回"},
    "bind.graph": {"en": "graph", "zh": "画布"},
    "bind.find_node": {"en": "find node", "zh": "找节点"},
    "bind.findings": {"en": "findings", "zh": "校验结果"},
    "bind.copy": {"en": "copy", "zh": "复制"},
    "banner.checking": {"en": "Checking store…\n", "zh": "正在校验…\n"},
    "banner.refreshing": {"en": "Refreshing store…\n", "zh": "正在刷新…\n"},
    "banner.refresh_failed": {"en": "⚠ Refresh failed; showing the previous tree: {error}\n",
                              "zh": "⚠ 刷新失败，保留上次的树：{error}\n"},
    "banner.checked": {"en": "Validation {ms} ms\n", "zh": "校验 {ms} ms\n"},
    "topo.hidden": {"en": " · {total} hidden ({abandoned} abandoned) · f to show",
                    "zh": " · 隐藏 {total} 个（{abandoned} 个已放弃）· f 展开"},
    "topo.focus_hidden": {"en": " · {n} outside focus · p to show", "zh": " · {n} 个不在当前谱系 · p 展开"},
    "detail.decision": {"en": "Decision: {id}\n", "zh": "决策：{id}\n"},
    "detail.abandoned_reason": {"en": "Abandoned: ", "zh": "放弃原因："},
    "lookup.nodes": {"en": "Find nodes (including hidden nodes) · Enter to jump · Ctrl+Y to copy ID",
                     "zh": "查找节点（含隐藏节点）· Enter 跳转 · Ctrl+Y 复制 ID"},
    "lookup.findings": {"en": "Findings · Enter to jump to a node · Ctrl+Y to copy the full diagnostic",
                        "zh": "校验结果 · Enter 跳转到节点 · Ctrl+Y 复制完整诊断"},
    "lookup.query": {"en": "Search…", "zh": "搜索…"},
    "lookup.record": {"en": "Record", "zh": "记录"},
    "lookup.summary": {"en": "Summary", "zh": "摘要"},
    "lookup.empty": {"en": "No matching entries", "zh": "没有匹配项"},
    "lookup.copied": {"en": "Copied", "zh": "已复制"},
    "graph.open_manually": {"en": "Could not launch a browser. Open: {path}", "zh": "无法启动浏览器，请打开：{path}"},
    "graph.error": {"en": "Could not open graph: {error}", "zh": "无法打开画布：{error}"},
    "graph.label": {"en": "Experiment Graph", "zh": "实验谱系画布"},
    "graph.snapshot": {"en": "Read-only snapshot · Refresh in the Viewer and press G again for updates",
                       "zh": "只读快照 · 在查看器刷新后再按 G 可更新"},
    "graph.hint": {"en": "Drag canvas to pan · drag a node to move it · scroll to zoom",
                   "zh": "拖动画布平移 · 拖动节点调整位置 · 滚轮缩放"},
    "graph.fit": {"en": "Fit", "zh": "全览"},
    "graph.reset": {"en": "Reset layout", "zh": "重置布局"},
    "graph.search": {"en": "Find node · Enter", "zh": "查找节点 · Enter"},
    "graph.empty": {"en": "No experiment nodes", "zh": "无实验节点"},
    "graph.no_match": {"en": "No matching node", "zh": "没有匹配的节点"},
    "graph.parents": {"en": "Parents", "zh": "父节点"},
    "graph.decision": {"en": "Decision", "zh": "决策"},
    "graph.hypothesis": {"en": "Hypothesis", "zh": "假设"},
    "graph.analysis": {"en": "Analysis", "zh": "分析"},
    "graph.zoom_in": {"en": "Zoom in", "zh": "放大"},
    "graph.zoom_out": {"en": "Zoom out", "zh": "缩小"},
    "graph.abandoned_reason": {"en": "Why abandoned", "zh": "放弃原因"},
    "graph.dataset": {"en": "Data Identity", "zh": "数据身份"},
    "graph.primary": {"en": "Primary Metric", "zh": "主指标"},
    "graph.kind": {"en": "Kind", "zh": "类型"},
}


CATALOG.update({f"ui.{key}": {"en": en, "zh": zh} for key, en, zh in (
    ("graph", "Lineage", "谱系"), ("list", "List", "列表"),
    ("read", "Detail", "细读"), ("compare", "Compare", "对比"),
    ("findings", "Findings", "校验"), ("root", "Root", "起点"),
    ("depth", "Depth {depth}", "深度 {depth}"), ("merge", "Merge", "合流"),
    ("search_prompt", "Find by ID or title", "按编号或标题搜索"),
    ("done", "Done", "完成"), ("running", "Running", "运行中"),
    ("planned", "Planned", "计划中"), ("failed", "Failed", "失败"),
    ("pruned", "Pruned", "已剪枝"), ("abandoned", "Abandoned", "已放弃"),
    ("gate", "Gate breached", "保护门未过"), ("node", "Node", "节点"),
    ("status", "Status", "状态"), ("primary", "Primary", "主指标"),
    ("dataset", "Data version", "数据版本"), ("undeclared", "Undeclared", "未声明"),
    ("severity", "Severity", "级别"), ("record", "Record", "节点 / 记录"),
    ("rule", "Rule", "规则"), ("blocking", "Blocking", "阻断"), ("advisory", "Advisory", "提示"),
    ("nodes", "{count} nodes", "{count} 节点"), ("local", "Local lineage", "当前谱系"),
    ("finding_count", "{count} findings", "{count} 条发现"), ("readonly", "Read-only", "只读"),
    ("choose", "Select", "选择"), ("jump", "Jump", "跳转"), ("cancel", "Cancel", "取消"),
    ("jump_node", "Go to node", "跳到所选节点"), ("focus", "Switch pane", "切换焦点"),
    ("keys", "Keys", "按键"), ("remove", "Remove selected", "移出所选"),
    ("clear", "Clear", "清空"), ("scroll", "Scroll", "滚动"), ("full", "Full record", "完整记录"),
    ("back", "Back", "返回"), ("search", "Search", "搜索"),
    ("pin", "Toggle compare", "加入 / 移出对比"), ("unpin_all", "Clear comparison", "清空对比"),
    ("move_vertical", "Same column / Select row / Scroll text", "同列移动 / 表中选行 / 正文滚动"),
    ("move_horizontal", "Move between columns", "在图上逐列移动"),
    ("pan", "Pan", "平移"), ("density", "Density", "密度"), ("center", "Center", "居中"),
    ("refresh", "Refresh", "刷新"), ("quit", "Quit", "退出"),
    ("no_match", "No matching nodes.", "没有匹配节点。"),
    ("no_nodes", "No experiment nodes.", "没有实验节点。"),
    ("checking", "Validating…", "正在校验…"), ("loading", "Scanning…", "正在读取…"),
    ("scanned", "Scan {ms:.0f} ms", "扫描 {ms:.0f} ms"),
    ("validated", "Validation {ms:.0f} ms", "校验 {ms:.0f} ms"),
    ("scan_error", "Scan failed: {error}", "读取失败：{error}"),
    ("validation_error", "Validation failed: {error}", "校验失败：{error}"),
    ("no_findings", "No validation findings.", "没有校验发现。"),
    ("scan_warnings", "Read errors", "读取异常"),
    ("no_pins", "No nodes selected for comparison", "暂无对比节点"),
    ("pin_hint", "Select a node in Lineage or List and press c to add it. Press 4 to return here.",
     "在谱系或列表中选中节点，按 c 加入对比。按 4 返回此页。"),
    ("temporary", "Temporary comparisons are not saved.", "临时对比不保存。"),
    ("pin_count", "Temporary comparison · {count} nodes", "临时对比 · {count} 个节点"),
    ("another", "Press c on another node to add it.", "再选一个节点，按 c 加入对比。"),
    ("unknown_data", "Data version undeclared. No deltas or ranking.", "有节点未声明数据版本，不计算差值或排名。"),
    ("mismatch", "Primary metrics or data versions differ. No deltas or ranking.",
     "主指标或数据版本不同，不计算差值或排名。"),
    ("missing_readout", "One or more primary readouts are missing.", "有节点没有主指标读数。"),
    ("recorded", "Recorded Comparisons", "已记录的对比"),
    ("pinned", "Added to comparison", "已加入对比"),
    ("identity_missing", "Data version undeclared", "数据版本未声明"),
    ("hypothesis", "Hypothesis", "假设"), ("analysis", "Analysis", "分析"),
    ("not_recorded", "Not recorded.", "暂无记录。"), ("parents", "Parents", "前置节点"),
    ("no_parents", "Root node", "根节点"), ("main_metric", "Primary metric", "主指标"),
)})


def make_t(lang: str):
    """Build a translator t(key, **kw) for a supported language.

    A known key missing the requested language falls back to its English
    string (such a gap is a bug — the catalog-completeness test catches it).
    An unknown key returns the key itself so the UI still renders; the
    key-usage test catches that too.
    """
    if lang not in SUPPORTED:
        raise ValueError(
            f"unsupported language {lang!r}; supported: {', '.join(SUPPORTED)}")

    def t(key: str, **kw) -> str:
        entry = CATALOG.get(key)
        if entry is None:
            return key
        text = entry.get(lang) or entry.get("en") or key
        return text.format(**kw)

    return t
