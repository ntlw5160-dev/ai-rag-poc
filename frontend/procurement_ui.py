from __future__ import annotations

import html
import json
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
    "ITDomain": "#7359ad",
}
NODE_LABELS = {
    "Agency": "기관",
    "BidNotice": "공고·사업",
    "Contract": "계약",
    "Supplier": "업체",
    "BusinessType": "업무구분",
    "ITDomain": "IT 분야",
    "Category": "세부분야",
    "Technology": "기술",
    "Region": "지역",
}
RELATIONSHIP_LABELS = {
    "ANNOUNCED_AS": "공고로 전환",
    "AWARDED_TO": "수주",
    "BELONGS_TO": "소속",
    "COMPETED_WITH": "경쟁",
    "COOPERATED_WITH": "협력",
    "DEMANDED": "수요",
    "DEMANDED_CONTRACT": "계약 수요",
    "DEMANDED_PRESPEC": "사전규격 수요",
    "IN_CATEGORY": "사업 분류",
    "IN_BUSINESS_TYPE": "업무구분",
    "IN_IT_DOMAIN": "IT 분야",
    "ISSUED": "발주",
    "ISSUED_OR_DEMANDED": "발주 또는 수요",
    "MAINTENANCE_PROJECT": "유지보수 사업",
    "PARTICIPATED_IN": "투찰 참여",
    "PLANS": "발주 계획",
    "PUBLISHED_PRESPEC": "사전규격 공개",
    "REQUIRES_TECH": "요구 기술",
    "RESULTED_IN": "계약 결과",
    "SIGNED": "계약 체결",
    "SIGNED_OR_DEMANDED": "계약 또는 수요",
    "USES_TECH": "사용 기술",
}
LAYER_ORDER = ["Agency", "BidNotice", "Contract", "Supplier", "BusinessType", "ITDomain", "Technology", "Region", "Category"]
LAYER_CAPS = {"Agency": 8, "BidNotice": 18, "Contract": 10, "Supplier": 16, "BusinessType": 3, "ITDomain": 8, "Category": 0, "Technology": 4, "Region": 4}

QUESTION_TYPE_LABELS = {
    "agency_relationship": "기관 중심 사업관계",
    "supplier_expansion": "업체 사업영역 확장",
    "competition_landscape": "특정 사업 경쟁구도",
    "maintenance_relationship": "유지보수 경쟁·협력",
    "market_ecosystem": "신규사업 시장 생태계",
    "auto": "질문 의도 자동 판별",
}


def analysis_context_html(result: dict[str, Any]) -> str:
    """Render the interpreted question scope and actual execution stages."""
    filters = result.get("filters") or {}
    metrics = result.get("metrics") or {}
    metadata = result.get("search_metadata") or {}
    question_type = str(result.get("question_type") or "auto")

    entity_values: list[str] = []
    for value in (
        metrics.get("agency_name") or filters.get("agency_name"),
        metrics.get("supplier_name") or filters.get("supplier_name"),
    ):
        if value:
            entity_values.append(str(value))
    years = [filters.get("start_year"), filters.get("end_year")]
    if all(year is not None for year in years):
        entity_values.append(f"{years[0]}~{years[1]}년")
    entity_values.extend(str(value) for value in (filters.get("business_types") or []) if value)
    if filters.get("it_only"):
        entity_values.append("IT 사업")
    entity_values.extend(str(value) for value in (filters.get("it_categories") or []) if value)
    entity_values = list(dict.fromkeys(entity_values)) or ["질문에서 분석 대상 추출"]

    vector_count = int(metadata.get("vector_candidates") or 0)
    lexical_count = int(metadata.get("lexical_candidates") or 0)
    reranker_used = bool(metadata.get("reranker_used"))
    use_gds = bool(filters.get("use_gds", True))
    plan = [
        f"하이브리드 검색 {vector_count + lexical_count}건",
        "Neo4j 관계 조회",
    ]
    if use_gds:
        plan.append("GDS 네트워크 분석")
    if reranker_used:
        plan.append("유사도 재정렬")
    plan.append("근거 기반 결과 해석")

    tags = "".join(f'<span class="analysis-tag">{html.escape(value)}</span>' for value in entity_values[:8])
    stages = '<i>→</i>'.join(f'<span>{html.escape(value)}</span>' for value in plan)
    intent = html.escape(QUESTION_TYPE_LABELS.get(question_type, "공공조달 관계분석"))
    return f"""
<div class="analysis-context-grid">
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">1</b>질문 의도 분류</div>
    <div class="analysis-tag-list"><span class="analysis-tag">{intent}</span><span class="analysis-tag">복합 관계질의</span></div>
  </div>
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">2</b>핵심 분석 대상</div>
    <div class="analysis-tag-list">{tags}</div>
  </div>
  <div class="analysis-context-card">
    <div class="analysis-context-head"><b class="analysis-step-number">3</b>분석 실행 계획</div>
    <div class="analysis-plan">{stages}</div>
  </div>
</div>"""


def _visible_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    max_nodes: int = 60,
    max_edges: int = 160,
    priority_node_ids: set[str] | None = None,
    max_bid_nodes: int = 18,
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
    priority_node_ids = priority_node_ids or set()
    priority_neighbors = set(priority_node_ids)
    for edge in valid_edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in priority_node_ids:
            priority_neighbors.add(target)
        if target in priority_node_ids:
            priority_neighbors.add(source)
    labels = LAYER_ORDER + sorted(set(grouped) - set(LAYER_ORDER))
    for label in labels:
        candidates = sorted(
            grouped.get(label, []),
            key=lambda node: (
                str(node.get("id")) not in priority_neighbors,
                -degree[str(node.get("id"))],
                str(node.get("name") or node.get("id")),
            ),
        )
        cap = max_bid_nodes if label == "BidNotice" else LAYER_CAPS.get(label, 4)
        for node in candidates[:cap]:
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


def filter_relationship_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    business_type: str | None = None,
    supplier_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    node_by_id = {str(node.get("id")): node for node in nodes}
    work_labels = {"BidNotice", "Contract"}
    work_ids = {
        node_id
        for node_id, node in node_by_id.items()
        if node.get("label") in work_labels
        and (
            not business_type
            or str((node.get("properties") or {}).get("business_type") or "") == business_type
        )
    }
    if business_type and not work_ids:
        type_ids = {
            node_id
            for node_id, node in node_by_id.items()
            if node.get("label") == "BusinessType" and str(node.get("name")) == business_type
        }
        for edge in edges:
            source, target = str(edge.get("source")), str(edge.get("target"))
            if source in type_ids and node_by_id.get(target, {}).get("label") in work_labels:
                work_ids.add(target)
            if target in type_ids and node_by_id.get(source, {}).get("label") in work_labels:
                work_ids.add(source)
    if not business_type:
        work_ids = {node_id for node_id, node in node_by_id.items() if node.get("label") in work_labels}

    if supplier_id:
        related_bids: set[str] = set()
        for edge in edges:
            source, target = str(edge.get("source")), str(edge.get("target"))
            if source == supplier_id and target in work_ids:
                related_bids.add(target)
            if target == supplier_id and source in work_ids:
                related_bids.add(source)
        work_ids = related_bids

    allowed_ids = set(work_ids)
    for edge in edges:
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source in work_ids:
            neighbor = node_by_id.get(target)
            if neighbor and (not supplier_id or neighbor.get("label") != "Supplier" or target == supplier_id):
                allowed_ids.add(target)
        if target in work_ids:
            neighbor = node_by_id.get(source)
            if neighbor and (not supplier_id or neighbor.get("label") != "Supplier" or source == supplier_id):
                allowed_ids.add(source)
    if supplier_id:
        allowed_ids.add(supplier_id)

    filtered_nodes = [node for node in nodes if str(node.get("id")) in allowed_ids]
    filtered_edges = [
        edge
        for edge in edges
        if str(edge.get("source")) in allowed_ids and str(edge.get("target")) in allowed_ids
    ]
    return filtered_nodes, filtered_edges


def relationship_graph_html(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    priority_node_ids: set[str] | None = None,
    max_bid_nodes: int = 18,
    canvas_height: int = 720,
) -> str:
    compact = canvas_height <= 400
    max_nodes = max_bid_nodes + (10 if compact else 32)
    visible, visible_edges = _visible_graph(
        nodes,
        edges,
        max_nodes=max_nodes,
        max_edges=max(48 if compact else 120, max_bid_nodes * 5),
        priority_node_ids=priority_node_ids,
        max_bid_nodes=max_bid_nodes,
    )
    if not visible:
        return '<div style="padding:2rem;color:#68736d">표시할 관계 데이터가 없습니다.</div>'

    node_by_id = {str(node.get("id")): node for node in visible}
    degree: Counter[str] = Counter()
    for edge in visible_edges:
        degree[str(edge.get("source"))] += 1
        degree[str(edge.get("target"))] += 1

    agencies = [node for node in visible if str(node.get("label")) == "Agency"]
    primary_agency_id = ""
    if agencies:
        priority_agencies = [node for node in agencies if str(node.get("id")) in (priority_node_ids or set())]
        primary = max(priority_agencies or agencies, key=lambda node: degree[str(node.get("id"))])
        primary_agency_id = str(primary.get("id"))

    columns: list[tuple[str, list[dict[str, Any]]]] = [
        ("분석 기관", [node for node in visible if str(node.get("id")) == primary_agency_id]),
        ("공고·계약", [node for node in visible if str(node.get("label")) in {"BidNotice", "Contract"}]),
        ("수행 업체", [node for node in visible if str(node.get("label")) == "Supplier"]),
        (
            "연관 정보",
            [
                node
                for node in visible
                if str(node.get("id")) != primary_agency_id
                and str(node.get("label")) not in {"BidNotice", "Contract", "Supplier"}
            ],
        ),
    ]
    columns = [(title, items) for title, items in columns if items]
    plot_width = 1120
    plot_height = max(260, canvas_height - 58)
    positions: dict[str, dict[str, float]] = {}
    headings: list[dict[str, Any]] = []
    for column_index, (title, column_nodes) in enumerate(columns):
        x = (column_index + 1) * plot_width / (len(columns) + 1)
        headings.append({"title": title, "x": round(x, 1)})
        ordered = sorted(column_nodes, key=lambda node: (-degree[str(node.get("id"))], str(node.get("name") or "")))
        usable_height = max(170, plot_height - 60)
        spacing = usable_height / max(1, len(ordered))
        for index, node in enumerate(ordered):
            positions[str(node.get("id"))] = {
                "x": round(x, 1),
                "y": round(48 + spacing * index + spacing / 2, 1),
            }

    elements: list[dict[str, Any]] = []
    for node in visible:
        node_id = str(node.get("id"))
        if node_id not in positions:
            continue
        label = str(node.get("label") or "Other")
        name = str(node.get("name") or node_id)
        max_chars = 12 if compact else 16
        short_name = name if len(name) <= max_chars else f"{name[:max_chars - 1]}…"
        elements.append(
            {
                "data": {
                    "id": node_id,
                    "name": name,
                    "display_name": short_name,
                    "label": label,
                    "type_name": NODE_LABELS.get(label, label),
                    "color": NODE_COLORS.get(label, "#79a6bd"),
                    "degree": degree[node_id],
                },
                "position": positions[node_id],
                "classes": "primary" if node_id == primary_agency_id else "",
            }
        )
    visible_ids = {item["data"]["id"] for item in elements}
    for index, edge in enumerate(visible_edges):
        source, target = str(edge.get("source")), str(edge.get("target"))
        if source not in visible_ids or target not in visible_ids:
            continue
        relationship_code = str(edge.get("relationship") or "")
        elements.append(
            {
                "data": {
                    "id": f"edge-{index}",
                    "source": source,
                    "target": target,
                    "relationship": RELATIONSHIP_LABELS.get(relationship_code, "관계"),
                }
            }
        )

    active_labels = [label for label in LAYER_ORDER if any(str(node.get("label")) == label for node in visible)]
    legend = "".join(
        f'<span><i style="background:{NODE_COLORS.get(label, "#79a6bd")}"></i>{html.escape(NODE_LABELS.get(label, label))}</span>'
        for label in active_labels
    )
    elements_json = json.dumps(elements, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    headings_json = json.dumps(headings, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f"""
<div class="graph-shell">
  <div class="graph-toolbar">
    <div class="legend">{legend}</div>
    <div class="buttons"><button id="zoomIn" title="확대">＋</button><button id="zoomOut" title="축소">－</button><button id="reset">초기화</button></div>
  </div>
  <div class="hint">마우스 휠: 확대·축소 · 빈 공간 드래그: 이동 · 노드 선택: 직접 연결 강조</div>
  <div class="graph-stage">
    <div id="columnHeadings" class="column-headings"></div>
    <div id="cy" role="img" aria-label="공공조달 관계 그래프"></div>
    <div id="nodeInfo" class="node-info">노드를 선택하면 전체 이름과 직접 연결 관계를 확인할 수 있습니다.</div>
    <div id="loadError" class="load-error" hidden>동적 그래프 라이브러리를 불러오지 못했습니다. 네트워크 연결 후 새로고침해 주세요.</div>
  </div>
</div>
<style>
  .graph-shell{{background:#fff;border:1px solid #ddd8c8;border-radius:10px;font-family:Arial,'Malgun Gothic',sans-serif;overflow:hidden}}
  .graph-toolbar{{display:flex;justify-content:space-between;align-items:center;padding:9px 14px;border-bottom:1px solid #ece8dc;gap:12px}}
  .legend{{display:flex;flex-wrap:wrap;gap:10px;font-size:12px;color:#46534d}} .legend span{{display:flex;align-items:center;gap:5px}} .legend i{{width:10px;height:10px;border-radius:3px}}
  .buttons{{white-space:nowrap}} .buttons button{{border:1px solid #c9d2cd;background:#fff;border-radius:8px;padding:4px 10px;margin-left:4px;cursor:pointer;font-weight:700;color:#34443c}}
  .buttons button:hover{{background:#eef6f3;border-color:#78a99a}}
  .hint{{padding:6px 14px;background:#f6f7f3;color:#6b756f;font-size:12px}}
  .graph-stage{{position:relative;height:{canvas_height}px;background:radial-gradient(circle at 50% 45%,#fff 0,#fff 58%,#f7faf9 100%);overflow:hidden}}
  #cy{{position:absolute;inset:34px 0 34px 0;cursor:grab}}
  .column-headings{{position:absolute;left:0;right:0;top:8px;height:25px;z-index:3;pointer-events:none}}
  .column-headings span{{position:absolute;transform:translateX(-50%);font-size:12px;font-weight:800;color:#52625b;white-space:nowrap}}
  .node-info{{position:absolute;left:12px;right:12px;bottom:8px;z-index:4;padding:5px 9px;border-radius:8px;background:rgba(247,249,247,.94);color:#637169;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;border:1px solid #e5ebe7}}
  .load-error{{position:absolute;inset:45% 16%;z-index:5;text-align:center;color:#a23b35;background:#fff3f1;border:1px solid #edc7c2;border-radius:10px;padding:14px}}
</style>
<script src="https://cdn.jsdelivr.net/npm/cytoscape@3.33.1/dist/cytoscape.min.js"></script>
<script>
(() => {{
  if(typeof cytoscape==='undefined'){{document.getElementById('loadError').hidden=false;return;}}
  const elements={elements_json};
  const headings={headings_json};
  const headingHost=document.getElementById('columnHeadings');
  headings.forEach(item=>{{const el=document.createElement('span');el.textContent=item.title;el.style.left=`${{item.x/1120*100}}%`;headingHost.appendChild(el);}});
  const cy=cytoscape({{
    container:document.getElementById('cy'),elements,
    layout:{{name:'preset',fit:true,padding:{38 if compact else 54}}},
    minZoom:.3,maxZoom:2.8,wheelSensitivity:.18,boxSelectionEnabled:false,
    style:[
      {{selector:'node',style:{{'background-color':'data(color)','label':'data(display_name)','width':{52 if compact else 66},'height':{52 if compact else 66},'shape':'ellipse','font-size':{9 if compact else 10},'font-weight':700,'color':'#17211d','text-wrap':'wrap','text-max-width':{58 if compact else 76},'text-valign':'center','text-halign':'center','border-width':3,'border-color':'#fff','text-outline-width':2,'text-outline-color':'#fff','overlay-opacity':0,'shadow-blur':10,'shadow-opacity':.14,'shadow-offset-y':2}}}},
      {{selector:'node[label = "BidNotice"], node[label = "Contract"]',style:{{'shape':'round-rectangle','width':{78 if compact else 102},'height':{38 if compact else 48},'text-max-width':{72 if compact else 94}}}}},
      {{selector:'node[label = "Supplier"]',style:{{'shape':'round-rectangle','width':{72 if compact else 92},'height':{40 if compact else 48},'text-max-width':{66 if compact else 84}}}}},
      {{selector:'node.primary',style:{{'width':{70 if compact else 88},'height':{70 if compact else 88},'border-color':'#217b68','border-width':4,'font-size':{10 if compact else 12}}}}},
      {{selector:'edge',style:{{'width':1.4,'line-color':'#aebdb6','target-arrow-color':'#aebdb6','target-arrow-shape':'triangle','curve-style':'bezier','opacity':.48,'arrow-scale':.72,'overlay-opacity':0}}}},
      {{selector:'.faded',style:{{'opacity':.07}}}},
      {{selector:'node.focused',style:{{'border-color':'#124f40','border-width':5,'z-index':20}}}},
      {{selector:'edge.focused',style:{{'opacity':1,'width':3,'line-color':'#247c67','target-arrow-color':'#247c67','label':'data(relationship)','font-size':9,'color':'#17493d','text-background-color':'#fff','text-background-opacity':.92,'text-background-padding':3,'text-rotation':'autorotate','z-index':10}}}}
    ]
  }});
  const info=document.getElementById('nodeInfo');
  const clearFocus=()=>{{cy.elements().removeClass('faded focused');info.textContent='노드를 선택하면 전체 이름과 직접 연결 관계를 확인할 수 있습니다.';}};
  cy.on('tap','node',event=>{{
    const node=event.target, neighborhood=node.closedNeighborhood();
    cy.elements().addClass('faded');neighborhood.removeClass('faded').addClass('focused');
    const relations=node.connectedEdges().map(edge=>edge.data('relationship')).filter(Boolean);
    const relationText=[...new Set(relations)].slice(0,4).join(' · ');
    info.textContent=`${{node.data('type_name')}} · ${{node.data('name')}} · 직접 연결 ${{node.degree()}}건${{relationText?' · '+relationText:''}}`;
  }});
  cy.on('tap',event=>{{if(event.target===cy)clearFocus();}});
  const fit=()=>{{clearFocus();cy.animate({{fit:{{eles:cy.elements(),padding:{38 if compact else 54}}},duration:220}});}};
  document.getElementById('zoomIn').onclick=()=>cy.zoom({{level:Math.min(2.8,cy.zoom()*1.2),renderedPosition:{{x:cy.width()/2,y:cy.height()/2}}}});
  document.getElementById('zoomOut').onclick=()=>cy.zoom({{level:Math.max(.3,cy.zoom()*.82),renderedPosition:{{x:cy.width()/2,y:cy.height()/2}}}});
  document.getElementById('reset').onclick=fit;
  cy.ready(()=>setTimeout(fit,0));
}})();
</script>"""
