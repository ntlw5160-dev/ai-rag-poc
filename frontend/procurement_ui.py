from __future__ import annotations

import html
from collections import Counter, defaultdict
from typing import Any


NODE_COLORS = {
    "Agency": "#5f9567",
    "Supplier": "#cf819a",
    "BidNotice": "#d8a745",
    "Contract": "#a989c2",
    "Category": "#5d91bd",
    "Technology": "#d779c9",
    "Region": "#75a971",
    "BusinessType": "#4f8fc0",
}
NODE_LABELS = {
    "Agency": "기관",
    "BidNotice": "공고·사업",
    "Contract": "계약",
    "Supplier": "업체",
    "BusinessType": "업무구분",
    "Category": "세부분야",
    "Technology": "기술",
    "Region": "지역",
}
LAYER_ORDER = ["Agency", "BidNotice", "Contract", "Supplier", "BusinessType", "Technology", "Region", "Category"]
LAYER_CAPS = {"Agency": 8, "BidNotice": 18, "Contract": 10, "Supplier": 16, "BusinessType": 3, "Category": 0, "Technology": 4, "Region": 4}


def _visible_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    max_nodes: int = 60,
    max_edges: int = 160,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_id = {str(node.get("id")): node for node in nodes if node.get("id") is not None}
    valid_edges = [edge for edge in edges if str(edge.get("source")) in by_id and str(edge.get("target")) in by_id]
    degree: Counter[str] = Counter()
    for edge in valid_edges:
        degree[str(edge.get("source"))] += 1
        degree[str(edge.get("target"))] += 1

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in nodes:
        grouped[str(node.get("label") or "Other")].append(node)

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    labels = LAYER_ORDER + sorted(set(grouped) - set(LAYER_ORDER))
    for label in labels:
        candidates = sorted(
            grouped.get(label, []),
            key=lambda node: (-degree[str(node.get("id"))], str(node.get("name") or node.get("id"))),
        )
        for node in candidates[: LAYER_CAPS.get(label, 4)]:
            node_id = str(node.get("id"))
            if node_id not in selected_ids and len(selected) < max_nodes:
                selected.append(node)
                selected_ids.add(node_id)

    visible_edges = [
        edge
        for edge in valid_edges
        if str(edge.get("source")) in selected_ids and str(edge.get("target")) in selected_ids
    ]
    visible_edges.sort(key=lambda edge: -(degree[str(edge.get("source"))] + degree[str(edge.get("target"))]))
    return selected, visible_edges[:max_edges]


def relationship_graph_html(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
    visible, visible_edges = _visible_graph(nodes, edges)
    if not visible:
        return '<div style="padding:2rem;color:#68736d">표시할 관계 데이터가 없습니다.</div>'

    width, height = 1240, 720
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in visible:
        grouped[str(node.get("label") or "Other")].append(node)
    active_labels = [label for label in LAYER_ORDER if grouped.get(label)]
    active_labels.extend(sorted(set(grouped) - set(active_labels)))
    column_gap = width / max(1, len(active_labels))
    positions: dict[str, tuple[float, float]] = {}
    headings: list[str] = []
    for column, label in enumerate(active_labels):
        x = column_gap * column + column_gap / 2
        headings.append(f'<text x="{x:.1f}" y="30" text-anchor="middle" class="layer-title">{html.escape(NODE_LABELS.get(label, label))}</text>')
        layer_nodes = grouped[label]
        step = (height - 90) / max(1, len(layer_nodes))
        for index, node in enumerate(layer_nodes):
            positions[str(node.get("id"))] = (x, 65 + step * index + step / 2)

    edge_svg: list[str] = []
    for edge in visible_edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source not in positions or target not in positions:
            continue
        x1, y1 = positions[source]
        x2, y2 = positions[target]
        relationship = html.escape(str(edge.get("relationship") or "관계"), quote=True)
        edge_svg.append(
            f'<line class="edge" data-source="{html.escape(source, quote=True)}" data-target="{html.escape(target, quote=True)}" '
            f'x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" marker-end="url(#arrow)"><title>{relationship}</title></line>'
        )

    node_svg: list[str] = []
    for node in visible:
        node_id = str(node.get("id"))
        x, y = positions[node_id]
        label = str(node.get("label") or "Other")
        name = str(node.get("name") or node_id)
        short = name if len(name) <= 18 else f"{name[:17]}…"
        node_svg.append(
            f'<g class="node" data-node-id="{html.escape(node_id, quote=True)}" tabindex="0">'
            f'<rect x="{x-75:.1f}" y="{y-17:.1f}" width="150" height="34" rx="10" fill="{NODE_COLORS.get(label, "#79a6bd")}" />'
            f'<text x="{x:.1f}" y="{y+4:.1f}" text-anchor="middle">{html.escape(short)}</text>'
            f'<title>{html.escape(name)} · {html.escape(NODE_LABELS.get(label, label))}</title></g>'
        )

    legend = "".join(
        f'<span><i style="background:{NODE_COLORS.get(label, "#79a6bd")}"></i>{html.escape(NODE_LABELS.get(label, label))}</span>'
        for label in active_labels
    )
    return f"""
<div class="graph-shell">
  <div class="graph-toolbar"><div class="legend">{legend}</div><div class="buttons"><button id="zoomIn">＋</button><button id="zoomOut">－</button><button id="reset">초기화</button></div></div>
  <div class="hint">마우스 휠: 확대·축소 · 빈 공간 드래그: 이동 · 노드 선택: 직접 연결 강조</div>
  <svg id="graph" viewBox="0 0 {width} {height}" role="img" aria-label="공공조달 관계 그래프">
    <defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#a5b3ac"/></marker></defs>
    <g id="viewport">{''.join(headings)}{''.join(edge_svg)}{''.join(node_svg)}</g>
  </svg>
</div>
<style>
  .graph-shell{{background:#fff;border:1px solid #ddd8c8;border-radius:10px;font-family:Arial,'Malgun Gothic',sans-serif;overflow:hidden}}
  .graph-toolbar{{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;border-bottom:1px solid #ece8dc;gap:12px}}
  .legend{{display:flex;flex-wrap:wrap;gap:10px;font-size:12px;color:#46534d}} .legend span{{display:flex;align-items:center;gap:5px}} .legend i{{width:10px;height:10px;border-radius:3px}}
  .buttons{{white-space:nowrap}} .buttons button{{border:1px solid #c9d2cd;background:#fff;border-radius:6px;padding:4px 9px;margin-left:4px;cursor:pointer}}
  .hint{{padding:7px 14px;background:#f6f7f3;color:#6b756f;font-size:12px}} #graph{{display:block;width:100%;height:720px;cursor:grab;touch-action:none}} #graph.dragging{{cursor:grabbing}}
  .layer-title{{font-size:15px;font-weight:700;fill:#34443c}} .edge{{stroke:#a5b3ac;stroke-width:1.25;opacity:.52;transition:.15s}}
  .node rect{{stroke:#fff;stroke-width:2;filter:drop-shadow(0 1px 1px rgba(0,0,0,.14));transition:.15s}} .node text{{font-size:10px;font-weight:700;fill:#17211d;pointer-events:none}}
  .node{{cursor:pointer;transition:.15s}} .dim{{opacity:.12!important}} .active-edge{{opacity:1!important;stroke:#285e4d;stroke-width:2.4}} .active-node rect{{stroke:#163f34;stroke-width:3}}
</style>
<script>
(() => {{
  const svg=document.getElementById('graph'), viewport=document.getElementById('viewport');
  const nodes=[...svg.querySelectorAll('.node')], edges=[...svg.querySelectorAll('.edge')];
  let scale=1, tx=0, ty=0, dragging=false, startX=0, startY=0;
  const apply=()=>viewport.setAttribute('transform',`translate(${{tx}} ${{ty}}) scale(${{scale}})`);
  const zoom=(factor)=>{{scale=Math.min(2.5,Math.max(.45,scale*factor));apply();}};
  const clear=()=>{{nodes.forEach(n=>n.classList.remove('dim','active-node'));edges.forEach(e=>e.classList.remove('dim','active-edge'));}};
  document.getElementById('zoomIn').onclick=()=>zoom(1.2); document.getElementById('zoomOut').onclick=()=>zoom(.8); document.getElementById('reset').onclick=()=>{{scale=1;tx=0;ty=0;apply();clear();}};
  svg.addEventListener('wheel',e=>{{e.preventDefault();zoom(e.deltaY<0?1.12:.89);}},{{passive:false}});
  svg.addEventListener('pointerdown',e=>{{if(e.target.closest('.node'))return;dragging=true;startX=e.clientX-tx;startY=e.clientY-ty;svg.classList.add('dragging');svg.setPointerCapture(e.pointerId);}});
  svg.addEventListener('pointermove',e=>{{if(!dragging)return;tx=e.clientX-startX;ty=e.clientY-startY;apply();}}); svg.addEventListener('pointerup',()=>{{dragging=false;svg.classList.remove('dragging');}});
  nodes.forEach(node=>node.addEventListener('click',e=>{{e.stopPropagation();clear();const id=node.dataset.nodeId,linked=new Set([id]);edges.forEach(edge=>{{if(edge.dataset.source===id||edge.dataset.target===id){{edge.classList.add('active-edge');linked.add(edge.dataset.source);linked.add(edge.dataset.target);}}else edge.classList.add('dim');}});nodes.forEach(item=>{{if(linked.has(item.dataset.nodeId))item.classList.add('active-node');else item.classList.add('dim');}});}}));
  svg.addEventListener('click',e=>{{if(!e.target.closest('.node'))clear();}});
}})();
</script>"""
