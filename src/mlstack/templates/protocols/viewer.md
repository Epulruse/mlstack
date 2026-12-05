# Viewer protocol

The **Viewer** reads the **Experiment Tree**. The agent writes its records; the human makes Branch Decisions in the agent conversation. The Viewer renders stored and derived evidence without changing either the project or the experiment records.

## Launch and navigate

From the project root, use an environment with PyYAML and Textual:

```text
python scripts/viewer.py [--root PATH] [--lang {en,zh}]
```

On Windows use `.venv\Scripts\python.exe scripts\viewer.py`. `--root` defaults to the working directory. The Viewer defaults to Chinese in a Chinese locale and English otherwise. It translates the interface, not project text, IDs, metric keys, or validator diagnostics.

| View | Use it to |
|---|---|
| `1` Lineage | Read the DAG. Arrows select by position: up/down stay in the same column; left/right go to the nearest nonempty column, preferring the same row. Drag or use `WASD` to pan, `−`/`+` to change density, `f` to center, and `l` to show the selected node's ancestry and descendants. |
| `2` List | Select by keyboard or mouse. Rows show status, Primary Metric readout, and Data Identity; row order is not a ranking. |
| `3` Detail | Read hypothesis, analysis, and parent IDs. `Enter` opens this view from Lineage or List, `Esc` returns, and `v` toggles the full record. |
| `4` Compare | See temporarily selected nodes and, separately, stored Comparisons. `c` adds or removes a node; in Compare it removes the selected row. `Shift+C` clears the selection. `◈` marks selected nodes. Nothing is saved. |
| `5` Findings | Select a finding and press `Enter` or `g` to jump to its node, if it has one. |

Use `/` to search IDs and titles, `Tab` to switch panes, and `?` to show shortcuts. All five views share one terminal window.

## Refresh and validation

- Read `experiments/*/{node,config}.yaml`, Comparisons, and Dataset Version records into memory without a persistent index. Read sealed receipts for sealed nodes and inline results for legacy nodes. Surface invalid receipts; do not fall back to another result source. Read run logs and artifact listings only in the full record.
- Scan at launch and on `r` in the background. Keep the previous graph usable until a newer scan is ready. Reuse the selected node and viewport where possible.
- Run the same validator as `scripts/validate.py` against the scan's in-memory file snapshot. Only the newest requested scan and its validation may update the view. Hide older Findings while the refresh is pending. Report scan and validation times separately in Findings.
- Render scan errors, validation failures, and blocking Findings without refusing to display the readable parts of the store. There is no watcher, daemon, browser window, or HTML snapshot.

## Evidence display

- Mark breached Gates, undeclared Data Identity, and missing Primary Metric values on completed nodes. The full record also exposes the code snapshot and patch status, configuration changes from each parent, and spread or interval metrics labelled by declared Uncertainty Axis. An undeclared axis is marked as such.
- Derive **current best** only within a **Comparable Set** (same Primary Metric key, same declared Data Identity, completed nodes with readouts). Mark a gate-breached best without excluding it from that set. Identify superseded Data Identity in the full record. See [contract.md](contract.md) for the ranking rules.
- Temporary comparisons show readouts side by side and warn about missing or mismatched Data Identity and Primary Metric keys. They make no claim and write no Comparison record.
- A stored Comparison's `claim` and `verdict` are authoritative. The Viewer derives means, ranges, and deltas from its recorded `sample`; it never upgrades the claim. Show the range test only if **both** sides have at least two independent `init` replicates, using the larger of their two ranges. Aggregate readouts from different Primary Metrics separately. Flag mismatched Data Identity rather than presenting a cross-version ranking.
