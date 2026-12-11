"use client";

import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, getNodesBounds, getViewportForBounds, useReactFlow, useStore,
  type Edge, type Node, type NodeProps, type Rect,
} from "@xyflow/react";
import { AlertTriangle, Building2, FileText, History, Layers, MapPin, Maximize, Minimize, Network, Server } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { dateLabel } from "@/lib/labels";
import type { AppealDetail, EvidenceGraph as Graph, GraphEdge, GraphNode, IncidentDetail } from "@/lib/types";

const kinds = {
  appeal: { label: "Обращение", icon: FileText },
  appeal_cluster: { label: "Группа обращений", icon: Layers },
  location: { label: "Место", icon: MapPin },
  service: { label: "Контекст", icon: Server },
  incident: { label: "Проблема", icon: Network },
  department: { label: "Подразделение", icon: Building2 },
  recurrence: { label: "Повторная волна", icon: History },
};

type EvidenceNodeData = Omit<GraphNode, "id" | "position"> & {
  appealId?: number;
  onAppeal: (id: number) => void;
  onExpand?: () => void;
  conditional: boolean;
  active: boolean;
};

type EvidenceNode = Node<EvidenceNodeData, "evidence">;

function EvidenceNodeCard({ data }: NodeProps<EvidenceNode>) {
  const { label, icon } = kinds[data.type];
  const { appealId, conditional, onExpand } = data;
  const Icon = conditional ? AlertTriangle : icon;
  const onClick = appealId === undefined ? onExpand : () => data.onAppeal(appealId);
  const content = (
    <>
      <span className="graph-node-kind"><Icon size={17} /> {conditional ? "Условный маршрут" : label}</span>
      <strong title={data.label}>{data.label}</strong>
      {data.subtitle && <small title={data.subtitle}>{data.type === "appeal" ? dateLabel(data.subtitle) : data.subtitle}</small>}
    </>
  );

  return (
    <div className={`graph-node node-${data.type} ${data.is_critical ? "node-critical" : ""} ${data.is_disputed && !conditional ? "node-disputed" : ""} ${conditional ? "node-conditional" : ""} ${data.active ? "node-active" : ""}`}>
      {!["appeal", "appeal_cluster", "recurrence"].includes(data.type) && <Handle id="left" type="target" position={Position.Left} isConnectable={false} />}
      {data.type === "incident" && <Handle id="recurrence" type="target" position={Position.Top} isConnectable={false} />}
      {onClick ? (
        <button type="button" className="graph-node-link nodrag nopan" onClick={onClick}>{content}</button>
      ) : <div className="graph-node-content">{content}</div>}
      {data.type !== "department" && <Handle type="source" position={data.type === "recurrence" ? Position.Bottom : Position.Right} isConnectable={false} />}
    </div>
  );
}

const minZoom = 0.04;
const nodeWidth = 218;
const nodeHeight = 88;
const officialDepartmentCode = /^D(?:0[1-9]|1[0-4])$/;
const departmentLabelPrefix = /^D(?:0[1-9]|1[0-4])\s*·\s*/;
const nodeTypes = { evidence: EvidenceNodeCard };
const fitOptions = { padding: 0.1, maxZoom: 1.15 };
const graphLabels = {
  "controls.ariaLabel": "Управление графом",
  "controls.zoomIn.ariaLabel": "Приблизить",
  "controls.zoomOut.ariaLabel": "Отдалить",
  "controls.fitView.ariaLabel": "Показать весь граф",
};

function clusterMembers(node: GraphNode, appeals: AppealDetail[], visibleIds: Set<string>) {
  const hiddenIds = new Set(node.hidden_appeal_ids);
  return appeals.filter((appeal) => !visibleIds.has(`appeal_${appeal.external_id}`) &&
    (hiddenIds.size === 0 || hiddenIds.has(appeal.external_id)));
}

function expandAppealClusters(graph: Graph, members: Map<string, AppealDetail[]>): Graph {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const isCritical = graph.nodes.some((entry) => entry.type === "incident" && entry.is_critical);
  for (const node of graph.nodes) {
    const hidden = members.get(node.id);
    if (!hidden?.length) {
      nodes.push(node);
      continue;
    }

    const clusterEdges = graph.edges.filter((edge) => edge.source === node.id);
    for (const appeal of hidden) {
      const id = `appeal_${appeal.external_id}`;
      nodes.push({
        id,
        type: "appeal",
        label: `${appeal.external_id}: ${appeal.redacted_text || "Обращение"}`,
        subtitle: appeal.timestamp,
        is_disputed: appeal.is_disputed,
        is_critical: isCritical,
        position: node.position,
      });
      for (const edge of clusterEdges) {
        edges.push({
          ...edge,
          id: `${edge.id}_${id}`,
          source: id,
          label: "",
          is_disputed: appeal.is_disputed,
          animated: appeal.is_disputed,
        });
      }
    }
  }
  return {
    nodes,
    edges: [...graph.edges.filter((edge) => !members.get(edge.source)?.length && !members.get(edge.target)?.length), ...edges],
  };
}

function layoutNodes(nodes: GraphNode[]) {
  const cards = nodes.filter(({ type }) => type === "appeal" || type === "appeal_cluster");
  const columns = cards.length > 4 ? 2 : 1;
  const rows = Math.ceil(cards.length / columns);
  const rowGap = 110;
  const offset = columns === 2 ? rowGap / 2 : 0;
  const centerY = Math.max(0, ((rows - 1) * rowGap + offset) / 2);
  const contextX = columns === 2 ? 520 : 270;
  const incidentX = contextX + 266;
  const positions = new Map(cards.map((card, index) => {
    const column = Math.floor(index / rows);
    return [card.id, { x: 8 + column * 242, y: (index % rows) * rowGap + column * offset }];
  }));
  const hubPositions = {
    location: { x: contextX, y: centerY },
    service: { x: contextX, y: centerY },
    incident: { x: incidentX, y: centerY },
    department: { x: incidentX + 266, y: centerY },
    recurrence: { x: incidentX, y: centerY - nodeHeight - 42 },
  };

  return nodes.map((node) => ({
    id: node.id,
    type: "evidence" as const,
    width: nodeWidth,
    height: nodeHeight,
    position: node.type === "appeal" || node.type === "appeal_cluster"
      ? positions.get(node.id) ?? { x: 0, y: 0 } : hubPositions[node.type],
    data: { ...node },
  }));
}

function GraphControls({ bounds }: { bounds: Rect }) {
  const { setViewport, viewportInitialized } = useReactFlow();
  const width = useStore((state) => state.width);
  const height = useStore((state) => state.height);

  const fit = useCallback(() => {
    if (!viewportInitialized || !width || !height) return;
    void setViewport(getViewportForBounds(bounds, width, height, minZoom, fitOptions.maxZoom, fitOptions.padding));
  }, [bounds, width, height, viewportInitialized, setViewport]);

  useEffect(() => {
    fit();
  }, [fit]);

  return <Controls showInteractive={false} fitViewOptions={fitOptions} onFitView={fit} />;
}

export function EvidenceGraph({ detail, activeAppeal, onAppeal }: {
  detail: IncidentDetail;
  activeAppeal: number | null;
  onAppeal: (id: number) => void;
}) {
  const [largeViewport, setLargeViewport] = useState(false);
  const [showAllNodes, setShowAllNodes] = useState(false);
  const { graph, appeals, is_hypothesis: hypothesis, status } = detail;
  const clusterAppeals = useMemo(() => {
    const visibleIds = new Set(graph.nodes.filter(({ type }) => type === "appeal").map(({ id }) => id));
    return new Map(graph.nodes.filter(({ type }) => type === "appeal_cluster")
      .map((node) => [node.id, clusterMembers(node, appeals, visibleIds)]));
  }, [graph.nodes, appeals]);
  const expandableClusters = [...clusterAppeals.values()].filter((members) => members.length > 0);
  const hasHidden = expandableClusters.length > 0;
  const expandedNodeCount = graph.nodes.length + expandableClusters.reduce((count, members) => count + members.length - 1, 0);
  const expanded = hasHidden && showAllNodes;
  const visibleGraph = useMemo(() => expanded ? expandAppealClusters(graph, clusterAppeals) : graph, [expanded, graph, clusterAppeals]);
  const layout = useMemo(() => layoutNodes(visibleGraph.nodes), [visibleGraph.nodes]);
  const bounds = useMemo(() => getNodesBounds(layout), [layout]);
  const conditional = detail.route_is_conditional;
  const departmentId = detail.recommended_department_id;
  const nodes = useMemo<EvidenceNode[]>(() => {
    const appealIds = new Map(appeals.map((appeal) => [`appeal_${appeal.external_id}`, appeal.id]));
    return layout.map((entry) => {
      const node = entry.data;
      const appealId = appealIds.get(node.id);
      const hiddenCount = clusterAppeals.get(node.id)?.length ?? 0;
      const label = node.type === "department" && officialDepartmentCode.test(departmentId)
        ? `${departmentId} · ${node.label.replace(departmentLabelPrefix, "")}`
        : node.label;
      let subtitle = node.subtitle;
      if (node.type === "incident" && !node.is_critical && !hypothesis) subtitle = "Подтверждено сотрудником";
      if (node.type === "department" && status === "routed" && !conditional) subtitle = "Передано на проверку";
      if (hiddenCount) subtitle = `Нажмите, чтобы раскрыть все ${hiddenCount} обращений`;
      const onExpand = hiddenCount ? () => setShowAllNodes(true) : undefined;
      return {
        ...entry,
        ariaLabel: label,
        style: appealId !== undefined || onExpand ? { pointerEvents: "auto" } : undefined,
        data: { ...node, label, subtitle, appealId, active: appealId === activeAppeal, onAppeal, onExpand, conditional: conditional && node.type === "department" },
      };
    });
  }, [layout, appeals, hypothesis, status, activeAppeal, onAppeal, clusterAppeals, conditional, departmentId]);
  const edges = useMemo<Edge[]>(() => {
    const nodeById = new Map(visibleGraph.nodes.map((node) => [node.id, node]));
    return visibleGraph.edges.map((edge) => {
      const source = nodeById.get(edge.source);
      const target = nodeById.get(edge.target);
      const recurrence = source?.type === "recurrence" && target?.type === "incident";
      const route = conditional && target?.type === "department";
      const appealEdge = source?.type === "appeal" || source?.type === "appeal_cluster";
      const amber = route || edge.is_disputed;
      const isCritical = source?.is_critical || target?.is_critical;
      const color = amber ? "#9B630E" : recurrence ? "#8053A2" : isCritical ? "#B91C1C" : "#558581";
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        targetHandle: recurrence ? "recurrence" : "left",
        type: appealEdge ? "default" : "smoothstep",
        label: route ? "Условный маршрут" : appealEdge ? undefined : edge.label,
        ariaLabel: route ? "Условный маршрут" : edge.is_disputed ? "Спорная связь" : edge.label,
        animated: recurrence || edge.animated,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: 2, strokeDasharray: amber ? "7 5" : undefined },
        labelStyle: { fill: amber ? "#5C3D0A" : "#315653", fontSize: 13, fontWeight: 600 },
        labelBgPadding: [5, 3],
        labelBgBorderRadius: 4,
        labelBgStyle: { fill: amber ? "#F6E4B4" : "#F4F7F6", fillOpacity: 0.96 },
      };
    });
  }, [visibleGraph, conditional]);

  return (
    <section className="graph-section" aria-labelledby="graph-title">
      <div className="graph-heading section-heading">
        <h3 id="graph-title"><Network size={20} /> Граф связей</h3>
        <div className="graph-actions">
          {hasHidden && <button type="button" className="button" aria-expanded={expanded} onClick={() => setShowAllNodes(!expanded)}>
            <Layers size={15} /> {expanded ? "Свернуть в кластер" : `Раскрыть все ${expandedNodeCount} узлов`}
          </button>}
          <button type="button" className="icon-button" aria-label={largeViewport ? "Уменьшить область графа" : "Увеличить область графа"}
            title={largeViewport ? "Уменьшить область графа" : "Увеличить область графа"} onClick={() => setLargeViewport(!largeViewport)}>
            {largeViewport ? <Minimize size={17} /> : <Maximize size={17} />}
          </button>
        </div>
      </div>
      {nodes.length ? (
        <div className={`graph-viewport ${largeViewport ? "graph-expanded" : expanded ? "graph-cluster-open" : ""}`}>
          <ReactFlow<EvidenceNode>
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            minZoom={minZoom}
            maxZoom={2}
            nodesDraggable={false}
            nodesConnectable={false}
            nodesFocusable={false}
            edgesFocusable={false}
            elementsSelectable={false}
            deleteKeyCode={null}
            zoomOnScroll={false}
            zoomOnDoubleClick={false}
            disableKeyboardA11y
            ariaLabelConfig={graphLabels}
          >
            <Background gap={17} size={1.2} color="#c6dad6" />
            <GraphControls bounds={bounds} />
          </ReactFlow>
        </div>
      ) : <p className="graph-empty">Для этой проблемы ещё нет связей.</p>}
      <div className="graph-legend">
        <span><i /> Связь между узлами</span>
        {visibleGraph.edges.some((edge) => edge.is_disputed && !(conditional && visibleGraph.nodes.some(
          (node) => node.id === edge.target && node.type === "department"
        ))) && <span><i className="dashed" /> Спорная связь</span>}
        {conditional && <span><i className="dashed" /> Условный маршрут</span>}
        <span className="graph-tip">Нажмите на узел обращения, чтобы прочитать его</span>
      </div>
    </section>
  );
}
