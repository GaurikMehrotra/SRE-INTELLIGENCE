"use client";

import "@xyflow/react/dist/style.css";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Background, Controls, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useNodesState, type Edge, type Node } from "@xyflow/react";
import dagre from "dagre";
import { Radar, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/dialog";
import { Checkbox } from "@/components/ui/input";
import { Kv, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, Query, Spinner } from "@/components/ui/states";
import { Table, Td, Th, THead, Tr } from "@/components/ui/table";
import { api, unwrap, type S } from "@/lib/api/client";
import { P } from "@/lib/permissions";
import { useOrg } from "@/lib/session";
import { fmtDate, fmtMs, fmtValue, timeAgo } from "@/lib/utils";

const STATUS_COLOR: Record<string, string> = {
  healthy: "var(--success)",
  degraded: "var(--warning)",
  down: "var(--danger)",
  unknown: "var(--fg-muted)",
};
const W = 180;
const H = 56;

function layout(nodes: S<"TopologyNode">[], edges: S<"DependencyOut">[]) {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 30, ranksep: 90 });
  g.setDefaultEdgeLabel(() => ({}));
  nodes.forEach((n) => g.setNode(n.id, { width: W, height: H }));
  edges.forEach((e) => g.setEdge(e.source_service_id, e.target_service_id));
  dagre.layout(g);
  return new Map(nodes.map((n) => [n.id, g.node(n.id)]));
}

export default function TopologyPage() {
  const { orgId, base, can } = useOrg();
  const qc = useQueryClient();
  const [showInactive, setShowInactive] = useState(false);
  const [selected, setSelected] = useState<{ kind: "node" | "edge"; id: string } | null>(null);
  const q = useQuery({
    queryKey: ["topology", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/topology", { params: { path: { org_id: orgId } } })),
    refetchInterval: 60_000,
  });
  const changes = useQuery({
    queryKey: ["dep-changes", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/dependencies/changes", { params: { path: { org_id: orgId }, query: { limit: 50 } } })),
  });
  const discover = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/topology/discover", { params: { path: { org_id: orgId } } })),
    onSuccess: (r) => {
      toast.success(
        `Examined ${r.traces_examined} traces: ${r.edges_added} new, ${r.edges_reactivated} reactivated, ${r.edges_deactivated} deactivated edges` +
          (r.services_discovered.length ? `; discovered ${r.services_discovered.join(", ")}` : ""),
      );
      qc.invalidateQueries({ queryKey: ["topology", orgId] });
      qc.invalidateQueries({ queryKey: ["dep-changes", orgId] });
      qc.invalidateQueries({ queryKey: ["services", orgId] });
    },
  });
  const delEdge = useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/v1/orgs/{org_id}/dependencies/{dependency_id}", { params: { path: { org_id: orgId, dependency_id: id } } })),
    onSuccess: () => {
      toast.success("Dependency removed");
      setSelected(null);
      qc.invalidateQueries({ queryKey: ["topology", orgId] });
    },
  });

  const graph = useMemo(() => {
    if (!q.data) return null;
    const edges = q.data.edges.filter((e) => showInactive || e.is_active);
    const pos = layout(q.data.nodes, edges);
    const nodes: Node[] = q.data.nodes.map((n) => {
      const p = pos.get(n.id)!;
      return {
        id: n.id,
        position: { x: p.x - W / 2, y: p.y - H / 2 },
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        data: {
          label: (
            <div className="text-left">
              <div className="flex items-center gap-1.5">
                <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ background: STATUS_COLOR[n.status] ?? STATUS_COLOR.unknown }} aria-hidden />
                <span className="truncate font-medium">{n.display_name || n.name}</span>
              </div>
              <div className="text-[10px] text-fg-muted">
                {n.kind.replace("_", " ")} · tier {n.tier}
                {n.open_incidents ? ` · ${n.open_incidents} incident(s)` : ""}
                {n.firing_alerts ? ` · ${n.firing_alerts} alert(s)` : ""}
              </div>
            </div>
          ),
        },
        style: {
          width: W,
          borderRadius: 8,
          border: `1.5px solid ${STATUS_COLOR[n.status] ?? "var(--border)"}`,
          background: "var(--surface)",
          color: "var(--fg)",
          fontSize: 12,
          padding: 8,
        },
        ariaLabel: `${n.name}, ${n.status}`,
      };
    });
    const flowEdges: Edge[] = edges.map((e) => {
      const color = e.health === "down" ? "var(--danger)" : e.health === "degraded" ? "var(--warning)" : "var(--fg-muted)";
      return {
        id: e.id,
        source: e.source_service_id,
        target: e.target_service_id,
        animated: e.health === "degraded" || e.health === "down",
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: 1.5, strokeDasharray: e.is_active ? undefined : "4 4" },
        label: e.error_rate != null && e.error_rate > 0.01 ? fmtValue(e.error_rate, "ratio") : undefined,
        labelStyle: { fill: "var(--fg)", fontSize: 10 },
        labelBgStyle: { fill: "var(--surface)" },
      };
    });
    return { nodes, edges: flowEdges };
  }, [q.data, showInactive]);
  // Local React Flow state so nodes can be dragged and their measured size is kept
  // (the minimap only draws measured nodes). Re-seeded whenever the server graph changes.
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  useEffect(() => {
    setNodes(graph?.nodes ?? []);
    setEdges(graph?.edges ?? []);
  }, [graph, setNodes, setEdges]);

  const selNode = selected?.kind === "node" ? q.data?.nodes.find((n) => n.id === selected.id) : undefined;
  const selEdge = selected?.kind === "edge" ? q.data?.edges.find((e) => e.id === selected.id) : undefined;

  return (
    <>
      <PageHeader
        title="Dependency graph"
        description="Service-to-service calls discovered from traces plus manually registered edges. Colours reflect live health."
        actions={
          <>
            <Checkbox label="Show inactive edges" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
            {can(P.SERVICES_WRITE) && (
              <Button onClick={() => discover.mutate()} loading={discover.isPending}>
                <Radar className="h-4 w-4" /> Discover from traces
              </Button>
            )}
          </>
        }
      />
      <div className="grid gap-5 xl:grid-cols-[1fr_320px]">
        <Card className="h-[60vh] min-h-[420px] overflow-hidden">
          {q.isPending ? (
            <Spinner />
          ) : q.error ? (
            <ErrorState error={q.error} retry={() => q.refetch()} />
          ) : q.data.nodes.length === 0 ? (
            <EmptyState title="No services yet" description="Register services or run discovery to build the graph from traces." />
          ) : (
            <ReactFlow
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              fitView
              nodesDraggable
              nodesConnectable={false}
              onNodeClick={(_, n) => setSelected({ kind: "node", id: n.id })}
              onEdgeClick={(_, e) => setSelected({ kind: "edge", id: e.id })}
              onPaneClick={() => setSelected(null)}
              proOptions={{ hideAttribution: true }}
              colorMode="system"
              aria-label="Service dependency graph"
            >
              <Background color="var(--chart-grid)" />
              <Controls showInteractive={false} />
              <MiniMap
                pannable
                zoomable
                nodeColor={(n) => STATUS_COLOR[q.data.nodes.find((x) => x.id === n.id)?.status ?? "unknown"] ?? STATUS_COLOR.unknown}
              />
            </ReactFlow>
          )}
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title={selNode ? selNode.display_name || selNode.name : selEdge ? `${selEdge.source} → ${selEdge.target}` : "Details"} />
            <CardBody>
              {selNode ? (
                <div className="space-y-3">
                  <Kv
                    items={[
                      ["Status", <StatusBadge key="s" status={selNode.status} />],
                      ["Kind", selNode.kind],
                      ["Tier", selNode.tier],
                      ["Team", selNode.team_name ?? "—"],
                      ["Open incidents", selNode.open_incidents],
                      ["Firing alerts", selNode.firing_alerts],
                    ]}
                  />
                  <Link href={`${base}/services/${selNode.id}`} className="text-sm text-primary hover:underline">
                    Open service →
                  </Link>
                </div>
              ) : selEdge ? (
                <div className="space-y-3">
                  <Kv
                    items={[
                      ["Health", <StatusBadge key="h" status={selEdge.health} />],
                      ["Protocol", selEdge.protocol],
                      ["Active", selEdge.is_active ? "yes" : "no"],
                      ["Error rate", fmtValue(selEdge.error_rate, "ratio")],
                      ["p95", fmtMs(selEdge.p95_ms)],
                      ["Calls observed", selEdge.call_count],
                      ["Source", selEdge.discovered_from],
                      ["First seen", fmtDate(selEdge.first_seen_at)],
                      ["Last seen", timeAgo(selEdge.last_seen_at)],
                    ]}
                  />
                  {can(P.SERVICES_WRITE) && (
                    <ConfirmButton
                      title="Remove dependency?"
                      description={`${selEdge.source} → ${selEdge.target}. A discovered edge reappears if it is seen in traces again.`}
                      confirmLabel="Remove"
                      danger
                      loading={delEdge.isPending}
                      onConfirm={() => delEdge.mutateAsync(selEdge.id)}
                      trigger={(open) => (
                        <Button size="sm" variant="danger" onClick={open}>
                          <Trash2 className="h-3.5 w-3.5" /> Remove edge
                        </Button>
                      )}
                    />
                  )}
                </div>
              ) : (
                <p className="text-sm text-fg-muted">Select a service or an edge. Use the service page to add dependencies manually.</p>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Legend" />
            <CardBody className="flex flex-wrap gap-2 text-xs">
              {Object.keys(STATUS_COLOR).map((s) => (
                <StatusBadge key={s} status={s} />
              ))}
              <Badge>dashed = inactive</Badge>
              <Badge>animated = unhealthy edge</Badge>
            </CardBody>
          </Card>
        </div>
      </div>
      <Card className="mt-5">
        <CardHeader title="Recent topology changes" description="Edges added, reactivated or deactivated by discovery and manual edits" />
        <Query q={changes} empty={<EmptyState title="No changes recorded yet" />}>
          {(rows) => (
            <Table label="Topology changes">
              <THead>
                <tr>
                  <Th>When</Th>
                  <Th>Change</Th>
                  <Th>Edge</Th>
                </tr>
              </THead>
              <tbody>
                {rows.map((c) => (
                  <Tr key={c.id}>
                    <Td className="whitespace-nowrap">{fmtDate(c.detected_at)}</Td>
                    <Td>
                      <Badge tone={c.change === "added" ? "success" : c.change === "removed" || c.change === "deactivated" ? "warning" : "info"}>{c.change}</Badge>
                    </Td>
                    <Td className="font-mono text-xs">
                      {c.source} → {c.target}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Query>
      </Card>
    </>
  );
}
