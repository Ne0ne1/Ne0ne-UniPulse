"use client";

import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, getNodesBounds, getViewportForBounds, useReactFlow, useStore,
  type Edge, type Node, type NodeProps, type Rect,
} from "@xyflow/react";
import { Building2, FileText, MapPin, Maximize, Minimize, Network, Server } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { dateLabel } from "@/lib/labels";
import type { GraphNode, IncidentDetail } from "@/lib/types";

const kinds = {
  appeal: { label: "Обращение", icon: FileText },
  location: { label: "Место", icon: MapPin },
  service: { label: "Контекст", icon: Server },
  incident: { label: "Проблема", icon: Network },
  department: { label: "Подразделение", icon: Building2 },
};

type EvidenceNodeData = Omit<GraphNode, "id" | "position"> & {
  appealId?: number;
  onAppeal: (id: number) => void;
  active: boolean;
};

type EvidenceNode = Node<EvidenceNodeData, "evidence">;

function EvidenceNodeCard({ data }: NodeProps<EvidenceNode>) {
  const { label, icon: Icon } = kinds[data.type];
  const { appealId } = data;
  const content = (
    <>
      <span className="graph-node-kind"><Icon size={17} /> {label}</span>
      <strong title={data.label}>{data.label}</strong>
      {data.subtitle && <small>{data.type === "appeal" ? dateLabel(data.subtitle) : data.subtitle}</small>}
    </>
  );

  return (
    <div className={`graph-node node-${data.type} ${data.is_critical ? "node-critical" : ""} ${data.is_disputed ? "node-disputed" : ""} ${data.active ? "node-active" : ""}`}>
      {data.type !== "appeal" && <Handle type="target" position={Position.Left} isConnectable={false} />}
      {appealId !== undefined ? (
        <button type="button" className="graph-node-link nodrag nopan" onClick={() => data.onAppeal(appealId)}>{content}</button>
      ) : <div className="graph-node-content">{content}</div>}
      {data.type !== "department" && <Handle type="source" position={Position.Right} isConnectable={false} />}
    </div>
  );
}

const minZoom = 0.04;
const nodeWidth = 194;
const nodeHeight = 94;
const nodeTypes = { evidence: EvidenceNodeCard };
const fitOptions = { padding: 0.1, maxZoom: 1.15 };
const graphLabels = {
  "controls.ariaLabel": "Управление графом",
  "controls.zoomIn.ariaLabel": "Приблизить",
  "controls.zoomOut.ariaLabel": "Отдалить",
  "controls.fitView.ariaLabel": "Показать весь граф",
};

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
  const [expanded, setExpanded] = useState(false);
  const { graph, appeals, is_hypothesis: hypothesis, status } = detail;
  const layout = useMemo(() => graph.nodes.map((node) => ({
    id: node.id,
    type: "evidence" as const,
    width: nodeWidth,
    height: nodeHeight,
    position: { x: (node.position.x ?? 0) * 1.05, y: (node.position.y ?? 0) * 1.1 },
    data: { ...node },
  })), [graph.nodes]);
  const bounds = useMemo(() => getNodesBounds(layout), [layout]);
  const nodes = useMemo<EvidenceNode[]>(() => {
    const appealIds = new Map(appeals.map((appeal) => [`appeal_${appeal.external_id}`, appeal.id]));
    return layout.map((entry) => {
      const node = entry.data;
      const appealId = appealIds.get(node.id);
      let subtitle = node.subtitle;
      if (node.type === "incident" && !node.is_critical && !hypothesis) subtitle = "Подтверждено сотрудником";
      if (node.type === "department" && status === "routed") subtitle = "Передано на проверку";
      return {
        ...entry,
        ariaLabel: node.label,
        style: appealId === undefined ? undefined : { pointerEvents: "auto" },
        data: { ...node, subtitle, appealId, active: appealId === activeAppeal, onAppeal },
      };
    });
  }, [layout, appeals, hypothesis, status, activeAppeal, onAppeal]);
  const edges = useMemo<Edge[]>(() => {
    const criticalNodes = new Set(graph.nodes.filter((node) => node.is_critical).map((node) => node.id));
    return graph.edges.map((edge) => {
      const isCritical = criticalNodes.has(edge.source) || criticalNodes.has(edge.target);
      const color = edge.is_disputed ? "#9B630E" : isCritical ? "#B91C1C" : "#558581";
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        type: "smoothstep",
        label: edge.is_disputed ? "Спорная связь" : edge.label,
        animated: edge.animated,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: 2, strokeDasharray: edge.is_disputed ? "7 5" : undefined },
        labelStyle: { fill: edge.is_disputed ? "#5C3D0A" : "#315653", fontSize: 13, fontWeight: 600 },
        labelBgPadding: [5, 3],
        labelBgBorderRadius: 4,
        labelBgStyle: { fill: edge.is_disputed ? "#F6E4B4" : "#F4F7F6", fillOpacity: 0.96 },
      };
    });
  }, [graph]);

  return (
    <section className="graph-section" aria-labelledby="graph-title">
      <div className="graph-heading section-heading">
        <h3 id="graph-title"><Network size={20} /> Граф связей</h3>
        <button type="button" className="icon-button" aria-label={expanded ? "Свернуть граф" : "Развернуть граф"} title={expanded ? "Свернуть граф" : "Развернуть граф"} onClick={() => setExpanded(!expanded)}>
          {expanded ? <Minimize size={17} /> : <Maximize size={17} />}
        </button>
      </div>
      {nodes.length ? (
        <div className={`graph-viewport ${expanded ? "graph-expanded" : ""}`}>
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
        {graph.edges.some((edge) => edge.is_disputed) && <span><i className="dashed" /> Спорная связь</span>}
        <span className="graph-tip">Нажмите на узел обращения, чтобы прочитать его</span>
      </div>
    </section>
  );
}
