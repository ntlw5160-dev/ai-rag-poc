from __future__ import annotations

import html
import math
from typing import Any


NODE_COLORS = {
    "Agency": "#6ba36f",
    "Supplier": "#d58ca4",
    "BidNotice": "#d4a84f",
    "Contract": "#b594cc",
    "Category": "#d5a84e",
    "Technology": "#e98bd9",
    "Region": "#78a86e",
}


def relationship_graph_html(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
    width, height = 980, 580
    visible = nodes[:45]
    node_map = {str(node.get("id")): node for node in visible}
    count = max(1, len(visible))
    cx, cy = width / 2, height / 2
    radius = min(width, height) * 0.37
    positions: dict[str, tuple[float, float]] = {}
    for index, node in enumerate(visible):
        angle = (2 * math.pi * index / count) - math.pi / 2
        positions[str(node.get("id"))] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))

    edge_svg: list[str] = []
    for edge in edges[:100]:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source not in positions or target not in positions:
            continue
        x1, y1 = positions[source]
        x2, y2 = positions[target]
        label = html.escape(str(edge.get("relationship") or ""))
        edge_svg.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#a9b6b0" stroke-width="1.4" marker-end="url(#arrow)"/>'
            f'<text x="{(x1+x2)/2:.1f}" y="{(y1+y2)/2:.1f}" font-size="9" fill="#68736d">{label}</text>'
        )

    node_svg: list[str] = []
    for node_id, node in node_map.items():
        x, y = positions[node_id]
        label = str(node.get("label") or "")
        name = html.escape(str(node.get("name") or node_id))
        short = name if len(name) <= 18 else f"{name[:17]}…"
        color = NODE_COLORS.get(label, "#79a6bd")
        node_svg.append(
            f'<g><circle cx="{x:.1f}" cy="{y:.1f}" r="34" fill="{color}" stroke="#ffffff" stroke-width="3">'
            f'<title>{name} ({html.escape(label)})</title></circle>'
            f'<text x="{x:.1f}" y="{y+4:.1f}" text-anchor="middle" font-size="10" font-weight="700" fill="#17211d">{short}</text></g>'
        )

    if not visible:
        return '<div style="padding:2rem;color:#68736d">표시할 관계 데이터가 없습니다.</div>'
    return f"""<div style="background:#fff;border:1px solid #ddd8c8;border-radius:8px;overflow:auto">
<svg viewBox="0 0 {width} {height}" width="100%" style="min-width:720px;font-family:Arial,'Malgun Gothic',sans-serif">
<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#a9b6b0"/></marker></defs>
{''.join(edge_svg)}{''.join(node_svg)}</svg></div>"""
