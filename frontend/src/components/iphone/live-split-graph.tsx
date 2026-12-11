"use client";

import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { ArrowUpRight, Building2, FileStack, FileText, MapPin, Network, Repeat2, Search, Server, X } from "lucide-react";
import { useMemo, useState } from "react";
import type { GraphIncident, GraphNode } from "./mobile-api";
import { statuses } from "./mobile-content";

const kinds = {
  appeal: { label: "Обращение", icon: FileText },
  appeal_cluster: { label: "Группа обращений", icon: FileStack },
  location: { label: "Место", icon: MapPin },
  service: { label: "Сервис", icon: Server },
  incident: { label: "Инцидент", icon: Network },
  department: { label: "Подразделение", icon: Building2 },
  recurrence: { label: "Повторная волна", icon: Repeat2 },
};

type SplitNode = Node<GraphNode & { highlighted: boolean; departmentCode?: string }, "mobileEvidence">;
const officialDepartmentCode = /^D(?:0[1-9]|1[0-4])$/;

function NodeCard({ data }: NodeProps<SplitNode>) {
  const { label, icon: Icon } = kinds[data.type];
  const entry = data.type === "appeal" || data.type === "appeal_cluster" || data.type === "recurrence";
  return (
    <div className="um-graph-node" data-kind={data.type} data-disputed={data.is_disputed} data-critical={data.is_critical} data-highlighted={data.highlighted}>
      {!entry && <Handle type="target" position={Position.Left} isConnectable={false} />}
      {data.type === "incident" && <Handle id="recurrence" type="target" position={Position.Top} isConnectable={false} />}
      <span className="um-graph-kind">
        <Icon size={15} aria-hidden="true" /> {label}
        {data.departmentCode && <b className="um-graph-code">{data.departmentCode}</b>}
      </span>
      <strong title={data.label}>{data.label}</strong>
      {data.subtitle && <small title={data.subtitle}>{data.subtitle}</small>}
      {data.type !== "department" && <Handle type="source" position={data.type === "recurrence" ? Position.Bottom : Position.Right} isConnectable={false} />}
    </div>
  );
}

const nodeTypes = { mobileEvidence: NodeCard };
const fitOptions = { padding: .12, maxZoom: 1.15 };
const controlLabels = {
  "controls.ariaLabel": "Управление графом",
  "controls.zoomIn.ariaLabel": "Приблизить",
  "controls.zoomOut.ariaLabel": "Отдалить",
  "controls.fitView.ariaLabel": "Показать весь граф",
};

function GraphCanvas({ detail, externalId }: { detail: GraphIncident; externalId?: string }) {
  const [picked, setPicked] = useState<string>();
  const { graph } = detail;
  const nodes = useMemo<SplitNode[]>(() => {
    const incidentY = graph.nodes.find((node) => node.type === "incident")?.position.y ?? 0;
    const departmentCode = officialDepartmentCode.test(detail.recommended_department_id)
      ? detail.recommended_department_id : undefined;
    return graph.nodes.map((node) => ({
      id: node.id,
      type: "mobileEvidence",
      position: {
        x: node.position.x * .93,
        y: node.type === "recurrence" ? incidentY - 134 : node.position.y,
      },
      ariaLabel: node.type === "department" && departmentCode ? `${departmentCode} · ${node.label}` : node.label,
      data: {
        ...node,
        label: node.type === "department"
          ? node.label.replace(/^D(?:0[1-9]|1[0-4])\s*·\s*/, "")
          : node.label.replace(/^(#UC-[\da-f]{8})[\da-f]+:/i, "$1…:"),
        departmentCode: node.type === "department" ? departmentCode : undefined,
        subtitle: node.type === "incident" && !detail.is_hypothesis && !node.is_critical ? "Подтверждён" : node.subtitle,
        highlighted: Boolean(externalId && (
          node.id === `appeal_${externalId}` || node.hidden_appeal_ids?.includes(externalId)
        )),
      },
    }));
  }, [graph, detail.is_hypothesis, detail.recommended_department_id, externalId]);

  const edges = useMemo<Edge[]>(() => {
    const nodesById = new Map(graph.nodes.map((node) => [node.id, node]));
    return graph.edges.map((edge) => {
      const source = nodesById.get(edge.source);
      const target = nodesById.get(edge.target);
      const critical = source?.is_critical || target?.is_critical;
      const conditional = target?.type === "department" && detail.route_is_conditional;
      const amber = edge.is_disputed || conditional;
      const color = amber ? "#9a6020" : critical ? "#b84349" : "#4d827c";
      const label = edge.is_disputed ? "Спорно" : conditional ? "Условно" :
        source?.type === "recurrence" ? "Повтор" :
        target?.type === "department" ? "Маршрут" :
        source?.type === "appeal" ? undefined : edge.label;
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        targetHandle: nodesById.get(edge.source)?.type === "recurrence" ? "recurrence" : undefined,
        type: "smoothstep",
        label,
        animated: edge.animated,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: 2, strokeDasharray: amber ? "6 4" : undefined },
        labelStyle: { fill: amber ? "#77461a" : "#294f4c", fontSize: 14, fontWeight: 720 },
        labelBgPadding: [6, 4],
        labelBgBorderRadius: 5,
        labelBgStyle: { fill: "#f8fbfa", fillOpacity: .96 },
      };
    });
  }, [graph, detail.route_is_conditional]);

  const active = nodes.find((node) => node.id === picked)?.data;
  const members = active?.type === "appeal_cluster"
    ? detail.appeals.filter((appeal) => active.hidden_appeal_ids?.includes(appeal.external_id))
    : [];
  const appeal = active?.type === "appeal" ? detail.appeals.find((item) => `appeal_${item.external_id}` === active.id) : undefined;

  return (
    <div className="um-graph-canvas">
      <ReactFlow<SplitNode>
        key={nodes.length}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={fitOptions}
        minZoom={.12}
        maxZoom={2}
        zoomOnScroll={false}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesFocusable={false}
        deleteKeyCode={null}
        ariaLabelConfig={controlLabels}
        onNodeClick={(_, node) => setPicked(node.id)}
        onPaneClick={() => setPicked(undefined)}
      >
        <Background gap={20} size={1.3} color="#c0d8d3" />
        <Controls showInteractive={false} />
      </ReactFlow>
      {active && <aside className="um-graph-inspector" aria-label="Подробности узла">
        <div className="um-row"><strong>{active.label}</strong>
          <button type="button" className="um-square" aria-label="Закрыть узел" onClick={() => setPicked(undefined)}><X size={15} /></button></div>
        {members.length ? <ul>{members.map((member) => <li key={member.id}><b>{member.external_id}</b> {member.redacted_text || "Текст скрыт"}</li>)}</ul>
          : <p>{appeal ? appeal.redacted_text || "Текст скрыт" : active.subtitle}</p>}
      </aside>}
    </div>
  );
}

export function LiveSplitGraph({ detail, externalId, change, loading, error, disabled, onOpen, onRefresh }: {
  detail?: GraphIncident;
  externalId?: string;
  change?: string;
  loading: boolean;
  error: string;
  disabled: boolean;
  onOpen: (id: number) => void;
  onRefresh: () => void;
}) {
  return (
    <section className="um-graph" aria-label="Живой граф ИИ">
      <header className="um-graph-head">
        <div className="um-row">
          <div className="um-graph-brand"><span className="um-banner-icon"><Network size={20} /></span><h2>Живой граф ИИ</h2></div>
          {loading && <span className="um-live" role="status"><i /> Обновление</span>}
        </div>
        {detail && <>
          <div className="um-graph-meta">
            <span>Инцидент №{detail.id}</span>
            <span>{detail.is_hypothesis ? "Гипотеза ИИ" : "Подтверждённый инцидент"}</span>
            <span>{statuses[detail.status]}</span>
          </div>
          <h3>{detail.title}</h3>
          <div className="um-graph-route">
            <Building2 size={16} /><strong>{detail.recommended_department_id}</strong> {detail.recommended_department_name}
            {detail.route_is_conditional && <span className="um-chip um-chip-amber">Условный маршрут</span>}
          </div>
          <div className="um-graph-meta">
            <span className="um-chip um-chip-teal">Обращений: {detail.appeal_count}</span>
            {detail.has_disputed_links && <span className="um-chip um-chip-amber">Есть спорная связь</span>}
            {detail.is_safety_critical && <span className="um-chip um-chip-red">CRITICAL</span>}
          </div>
          {change && <p className="um-graph-change" role="status">{change}</p>}
        </>}
        {error && <div className="um-error" role="alert">{error} <button type="button" className="um-link" onClick={onRefresh}>Повторить</button></div>}
      </header>
      {detail?.graph.nodes.length ? <GraphCanvas key={detail.id} detail={detail} externalId={externalId} />
        : <div className="um-graph-empty">
          <Search size={26} />
          <p>{loading ? "Загружаем связи…" : "Выберите проблему в «Пульсе», отправьте заявку или ответьте на уточнение."}</p>
        </div>}
      <footer className="um-graph-footer">
        {detail && <button type="button" className="um-link" disabled={disabled} onClick={() => onOpen(detail.id)}>
          Открыть в кабинете сотрудника <ArrowUpRight size={16} />
        </button>}
      </footer>
    </section>
  );
}
