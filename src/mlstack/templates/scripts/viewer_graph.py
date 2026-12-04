"""Build a self-contained, offline, read-only graph from a Viewer snapshot."""
from __future__ import annotations

import json
from pathlib import Path


LABELS = (
    "label", "hint", "snapshot", "fit", "reset", "search", "empty", "no_match",
    "parents", "decision", "hypothesis", "analysis", "zoom_in", "zoom_out",
    "abandoned_reason", "dataset", "primary", "kind",
)


def graph_html(store, selected, lang, tr, fmt):
    nodes = []
    for n in store.ordered():
        metric, direction = n.primary
        nodes.append({
            "id": n.id,
            "title": n.title,
            "status": n.status,
            "depth": store.depths[n.id],
            "kind": store.kind[n.id],
            "parents": n.parents,
            "metric": metric,
            "direction": direction,
            "value": fmt(n.primary_value),
            "identity": n.identity,
            "decision": n.record.get("decision"),
            "reason": n.record.get("abandoned_reason"),
            "hypothesis": n.hypothesis,
            "analysis": n.analysis,
            "gate_breached": n.gate_breached,
        })
    labels = {key: tr(f"graph.{key}") for key in LABELS}
    payload = json.dumps({"nodes": nodes, "selected": selected, "labels": labels}, default=str)
    # Even application/json script elements are raw-text in HTML. Never let a
    # record terminate that element, and render its values only as text nodes.
    payload = payload.replace("<", "\\u003c")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    return template.replace("__LANG__", "zh" if lang == "zh" else "en").replace("__SNAPSHOT__", payload)
