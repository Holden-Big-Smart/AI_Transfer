// src/pages/RPAWorkbench/components/MainFlowCanvas.tsx
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Panel,
  Handle,
  Position,
  MarkerType,
  addEdge,
  useNodesState,
  useEdgesState,
  type Node,
  type Edge,
  type NodeProps,
  type Connection,
} from '@xyflow/react';
import dagre from 'dagre';
import {
  Layers,
  Save,
  LayoutGrid,
  ArrowRight,
  Edit3,
  Plus,
  Trash2,
  X,
  CheckCircle2,
  Circle,
  GitBranch,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import type {
  RpaMainFlow,
  RpaMainFlowEdge,
  RpaMainFlowNode,
  RpaSubflowItem,
  RpaSubflowParamContract,
} from '../../../types/rpa';

const LAYER_ACCENTS: Record<string, { badge: string; border: string }> = {
  '00': { badge: 'bg-sky-500/20 text-sky-400 border-sky-500/35', border: 'border-sky-500/45' },
  '01': { badge: 'bg-indigo-500/20 text-indigo-400 border-indigo-500/35', border: 'border-indigo-500/45' },
  '02': { badge: 'bg-blue-500/20 text-blue-400 border-blue-500/35', border: 'border-blue-500/50' },
  '98': { badge: 'bg-amber-500/20 text-amber-400 border-amber-500/35', border: 'border-amber-500/45' },
  '99': { badge: 'bg-rose-500/20 text-rose-400 border-rose-500/35', border: 'border-rose-500/45' },
};

interface MainNodeData extends Record<string, unknown> {
  subflow: RpaSubflowItem;
  onEnterSubflow: (subflowId: string) => void;
  onEditContract: (subflowId: string) => void;
}

type MainCanvasNode = Node<MainNodeData, 'mainSubflowNode'>;

interface MainEdgeData extends Record<string, unknown> {
  dataContract: string;
  kind: 'flow' | 'exception';
}

type MainCanvasEdge = Edge<MainEdgeData>;

function MainSubflowNode({ data, selected }: NodeProps<MainCanvasNode>) {
  const { subflow, onEnterSubflow, onEditContract } = data;
  const accent = LAYER_ACCENTS[subflow.layer_code] || {
    badge: 'bg-slate-500/20 text-slate-300 border-slate-500/35',
    border: 'border-slate-500/45',
  };
  const nodeCount = Array.isArray(subflow.flow_ir?.nodes) ? subflow.flow_ir.nodes.length : 0;
  const inputs = subflow.inputs || [];
  const outputs = subflow.outputs || [];
  const isVerified = subflow.acceptance_status === 'verified';

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-surface)',
        color: 'var(--text-primary)',
      }}
      className={`w-[290px] rounded-2xl border-2 shadow-lg transition-all ${
        selected ? 'border-blue-500 ring-2 ring-blue-500/30' : accent.border
      }`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!w-3 !h-3 !bg-blue-500 !border-2 !border-white"
      />

      {/* 卡片头部 */}
      <div
        style={{ borderColor: 'var(--border-subtle)' }}
        className="px-3.5 py-2.5 border-b flex items-center justify-between gap-2"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          <span className={`px-1.5 py-0.5 rounded-md border text-[10px] font-mono shrink-0 ${accent.badge}`}>
            {subflow.layer_code} 层
          </span>
          <span className="text-xs font-bold truncate" title={subflow.name}>
            {subflow.name}
          </span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span
            style={{ backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }}
            className="px-1.5 py-0.5 rounded text-[10px] font-mono"
            title="内部组件节点数"
          >
            {nodeCount} 节点
          </span>
          {isVerified ? (
            <span title="已验收通过" className="text-emerald-400">
              <CheckCircle2 size={13} />
            </span>
          ) : (
            <span title="草稿开发中" style={{ color: 'var(--text-muted)' }}>
              <Circle size={12} />
            </span>
          )}
        </div>
      </div>

      {/* 职责说明 + 输入/输出契约 */}
      <div className="px-3.5 py-2.5 space-y-2 text-[11px]">
        <p
          style={{ color: subflow.description ? 'var(--text-secondary)' : 'var(--text-muted)' }}
          className="line-clamp-2 leading-relaxed min-h-[30px]"
          title={subflow.description || '点击「编辑契约」补充该子流程的职责与出入参'}
        >
          {subflow.description || '暂未填写职责说明，可在右侧/弹窗编辑或由 AI 在 Main 画布自动规划'}
        </p>

        <div className="space-y-1">
          <div className="flex items-start gap-1.5">
            <span className="px-1 py-0.5 rounded bg-cyan-500/15 text-cyan-400 font-mono text-[9px] shrink-0">
              IN
            </span>
            <div className="flex flex-wrap gap-1 min-w-0">
              {inputs.length === 0 ? (
                <span style={{ color: 'var(--text-muted)' }} className="text-[10px]">
                  无入参
                </span>
              ) : (
                inputs.slice(0, 4).map((p, i) => (
                  <span
                    key={`${p.name}_${i}`}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                    className="px-1.5 py-0.5 rounded border text-[10px] font-mono truncate max-w-[195px]"
                    title={`${p.name} (${p.type || 'str'}): ${p.desc || ''}`}
                  >
                    {p.name}:{p.type || 'str'}
                  </span>
                ))
              )}
              {inputs.length > 4 && (
                <span style={{ color: 'var(--text-muted)' }} className="text-[10px]">
                  +{inputs.length - 4}
                </span>
              )}
            </div>
          </div>

          <div className="flex items-start gap-1.5">
            <span className="px-1 py-0.5 rounded bg-emerald-500/15 text-emerald-400 font-mono text-[9px] shrink-0">
              OUT
            </span>
            <div className="flex flex-wrap gap-1 min-w-0">
              {outputs.length === 0 ? (
                <span style={{ color: 'var(--text-muted)' }} className="text-[10px]">
                  无出参
                </span>
              ) : (
                outputs.slice(0, 4).map((p, i) => (
                  <span
                    key={`${p.name}_${i}`}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                    className="px-1.5 py-0.5 rounded border text-[10px] font-mono truncate max-w-[195px]"
                    title={`${p.name} (${p.type || 'any'}): ${p.desc || ''}`}
                  >
                    {p.name}:{p.type || 'any'}
                  </span>
                ))
              )}
              {outputs.length > 4 && (
                <span style={{ color: 'var(--text-muted)' }} className="text-[10px]">
                  +{outputs.length - 4}
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 底部操作栏（带 nodrag 防止误拖拽） */}
      <div
        style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)' }}
        className="px-3 py-2 border-t rounded-b-2xl flex items-center justify-between gap-2 nodrag nopan"
      >
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onEditContract(subflow.id);
          }}
          style={{ color: 'var(--text-secondary)', borderColor: 'var(--border-main)' }}
          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-[11px] hover:border-blue-500/50 hover:text-blue-400 transition-colors"
        >
          <Edit3 size={11} />
          <span>编辑契约</span>
        </button>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onEnterSubflow(subflow.id);
          }}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-medium transition-colors"
        >
          <span>进入子流程</span>
          <ArrowRight size={11} />
        </button>
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="!w-3 !h-3 !bg-emerald-500 !border-2 !border-white"
      />
    </div>
  );
}

const nodeTypes = {
  mainSubflowNode: MainSubflowNode,
};

function autoLayoutMain(nodes: MainCanvasNode[], edges: MainCanvasEdge[]): MainCanvasNode[] {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', ranksep: 110, nodesep: 65 });

  for (const n of nodes) {
    g.setNode(n.id, { width: 290, height: 175 });
  }
  for (const e of edges) {
    g.setEdge(e.source, e.target);
  }
  dagre.layout(g);

  return nodes.map((n) => {
    const pos = g.node(n.id);
    if (!pos) return n;
    return {
      ...n,
      position: {
        x: Math.round(pos.x - 145),
        y: Math.round(pos.y - 87),
      },
    };
  });
}

function buildMainNodes(
  subflows: RpaSubflowItem[],
  mainFlow: RpaMainFlow | undefined,
  onEnterSubflow: (subflowId: string) => void,
  onEditContract: (subflowId: string) => void
): MainCanvasNode[] {
  const posMap = new Map<string, { x: number; y: number }>();
  for (const mn of mainFlow?.nodes || []) {
    if (mn.subflow_id && mn.pos) {
      posMap.set(mn.subflow_id, mn.pos);
    }
  }

  return subflows.map((sf, idx) => {
    const savedPos = posMap.get(sf.id);
    const defaultPos =
      sf.layer_code === '99'
        ? { x: 420, y: 310 }
        : { x: 60 + idx * 350, y: 90 };
    return {
      id: sf.id,
      type: 'mainSubflowNode',
      position: savedPos || defaultPos,
      data: {
        subflow: sf,
        onEnterSubflow,
        onEditContract,
      },
    };
  });
}

function buildMainEdges(mainFlow: RpaMainFlow | undefined, subflows: RpaSubflowItem[]): MainCanvasEdge[] {
  const sfIds = new Set(subflows.map((s) => s.id));
  const rawEdges = (mainFlow?.edges || []).filter(
    (e) => sfIds.has(e.source_subflow_id) && sfIds.has(e.target_subflow_id)
  );
  return rawEdges.map((e, idx) => {
    const isExc = e.kind === 'exception';
    const contract = e.data_contract || '';
    return {
      id: e.id || `main_e_${idx}_${e.source_subflow_id}_${e.target_subflow_id}`,
      source: e.source_subflow_id,
      target: e.target_subflow_id,
      label: contract || (isExc ? '异常捕获转交' : '顺序流转'),
      animated: !isExc,
      style: {
        stroke: isExc ? '#f43f5e' : '#3b82f6',
        strokeWidth: 2,
        strokeDasharray: isExc ? '5,4' : undefined,
      },
      labelStyle: {
        fill: isExc ? '#fda4af' : '#93c5fd',
        fontSize: 10,
        fontFamily: 'monospace',
      },
      labelBgStyle: {
        fill: '#0f172a',
        fillOpacity: 0.85,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: isExc ? '#f43f5e' : '#3b82f6',
      },
      data: {
        dataContract: contract,
        kind: isExc ? 'exception' : 'flow',
      },
    };
  });
}

export default function MainFlowCanvas() {
  const {
    detail,
    enterSubflowCanvas,
    saveMainFlow,
    updateSubflowContract,
    showToast,
  } = useRpaStore();

  const mainFlow = detail?.project.main_flow;
  const subflows = useMemo(() => detail?.subflows || [], [detail?.subflows]);

  const [nodes, setNodes, onNodesChange] = useNodesState<MainCanvasNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<MainCanvasEdge>([]);
  const [dirtyForMain, setDirtyForMain] = useState<RpaMainFlow | undefined>(undefined);
  const dirty = Boolean(dirtyForMain && dirtyForMain === mainFlow);

  // 编辑边参数传递契约
  const [editingEdgeId, setEditingEdgeId] = useState<string | null>(null);
  const [edgeContractText, setEdgeContractText] = useState('');
  const [edgeKind, setEdgeKind] = useState<'flow' | 'exception'>('flow');

  // 编辑子流程职责与输入/输出契约弹窗
  const [editingSubflowId, setEditingSubflowId] = useState<string | null>(null);
  const [sfNameDraft, setSfNameDraft] = useState('');
  const [sfLayerDraft, setSfLayerDraft] = useState('02');
  const [sfDescDraft, setSfDescDraft] = useState('');
  const [sfInputsDraft, setSfInputsDraft] = useState<RpaSubflowParamContract[]>([]);
  const [sfOutputsDraft, setSfOutputsDraft] = useState<RpaSubflowParamContract[]>([]);
  const [isSavingContract, setIsSavingContract] = useState(false);

  const handleOpenContractModal = useCallback(
    (subflowId: string) => {
      const target = subflows.find((s) => s.id === subflowId);
      if (!target) return;
      setEditingSubflowId(target.id);
      setSfNameDraft(target.name || '');
      setSfLayerDraft(target.layer_code || '02');
      setSfDescDraft(target.description || '');
      setSfInputsDraft(Array.isArray(target.inputs) ? target.inputs.map((x) => ({ ...x })) : []);
      setSfOutputsDraft(Array.isArray(target.outputs) ? target.outputs.map((x) => ({ ...x })) : []);
    },
    [subflows]
  );

  useEffect(() => {
    setNodes(buildMainNodes(subflows, mainFlow, enterSubflowCanvas, handleOpenContractModal));
    setEdges(buildMainEdges(mainFlow, subflows));
  }, [subflows, mainFlow, enterSubflowCanvas, handleOpenContractModal, setNodes, setEdges]);

  const markDirty = useCallback(() => {
    setDirtyForMain(
      mainFlow || {
        nodes: [],
        edges: [],
      }
    );
  }, [mainFlow]);

  const buildMainFlowPayload = useCallback(
    (curNodes: MainCanvasNode[], curEdges: MainCanvasEdge[]): RpaMainFlow => {
      const mainNodes: RpaMainFlowNode[] = curNodes.map((n) => ({
        id: `m_${n.id}`,
        subflow_id: n.id,
        pos: {
          x: Math.round(n.position.x),
          y: Math.round(n.position.y),
        },
      }));
      const mainEdges: RpaMainFlowEdge[] = curEdges.map((e, idx) => ({
        id: e.id || `me_${idx + 1}`,
        source_subflow_id: e.source,
        target_subflow_id: e.target,
        data_contract: e.data?.dataContract || (typeof e.label === 'string' ? e.label : ''),
        kind: e.data?.kind === 'exception' ? 'exception' : 'flow',
      }));
      return {
        nodes: mainNodes,
        edges: mainEdges,
      };
    },
    []
  );

  const handleSaveMain = async () => {
    await saveMainFlow(buildMainFlowPayload(nodes, edges));
    setDirtyForMain(undefined);
  };

  const handleAutoLayout = () => {
    setNodes((prev) => autoLayoutMain(prev, edges));
    markDirty();
  };

  const handleConnect = useCallback(
    (connection: Connection) => {
      if (!connection.source || !connection.target || connection.source === connection.target) {
        return;
      }
      const srcSf = subflows.find((s) => s.id === connection.source);
      const dstSf = subflows.find((s) => s.id === connection.target);
      const outNames = (srcSf?.outputs || []).map((o) => o.name).filter(Boolean);
      const inNames = (dstSf?.inputs || []).map((i) => i.name).filter(Boolean);
      const autoContract =
        outNames.length > 0
          ? outNames.join(', ')
          : inNames.length > 0
            ? inNames.join(', ')
            : 'status, data';

      const newEdge: MainCanvasEdge = {
        id: `main_e_${Date.now()}_${connection.source}_${connection.target}`,
        source: connection.source,
        target: connection.target,
        label: autoContract,
        animated: true,
        style: { stroke: '#3b82f6', strokeWidth: 2 },
        labelStyle: { fill: '#93c5fd', fontSize: 10, fontFamily: 'monospace' },
        labelBgStyle: { fill: '#0f172a', fillOpacity: 0.85 },
        markerEnd: { type: MarkerType.ArrowClosed, color: '#3b82f6' },
        data: { dataContract: autoContract, kind: 'flow' },
      };
      setEdges((eds) => addEdge(newEdge, eds));
      markDirty();
    },
    [subflows, setEdges, markDirty]
  );

  const handleApplyEdgeEdit = () => {
    if (!editingEdgeId) return;
    const isExc = edgeKind === 'exception';
    const contract = edgeContractText.trim();
    setEdges((prev) =>
      prev.map((e) => {
        if (e.id !== editingEdgeId) return e;
        return {
          ...e,
          label: contract || (isExc ? '异常捕获转交' : '顺序流转'),
          animated: !isExc,
          style: {
            stroke: isExc ? '#f43f5e' : '#3b82f6',
            strokeWidth: 2,
            strokeDasharray: isExc ? '5,4' : undefined,
          },
          labelStyle: {
            fill: isExc ? '#fda4af' : '#93c5fd',
            fontSize: 10,
            fontFamily: 'monospace',
          },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: isExc ? '#f43f5e' : '#3b82f6',
          },
          data: {
            dataContract: contract,
            kind: edgeKind,
          },
        };
      })
    );
    markDirty();
    setEditingEdgeId(null);
  };

  const handleDeleteEdge = (edgeId: string) => {
    setEdges((prev) => prev.filter((e) => e.id !== edgeId));
    markDirty();
    if (editingEdgeId === edgeId) setEditingEdgeId(null);
  };

  const handleSaveContract = async () => {
    if (!editingSubflowId) return;
    const cleanName = sfNameDraft.trim();
    if (!cleanName) {
      showToast('err', '子流程名称不能为空');
      return;
    }
    setIsSavingContract(true);
    try {
      await updateSubflowContract(editingSubflowId, {
        name: cleanName,
        layer_code: sfLayerDraft,
        description: sfDescDraft.trim(),
        inputs: sfInputsDraft.filter((p) => p.name.trim()),
        outputs: sfOutputsDraft.filter((p) => p.name.trim()),
      });
      setEditingSubflowId(null);
    } finally {
      setIsSavingContract(false);
    }
  };

  return (
    <div
      style={{ backgroundColor: 'var(--bg-base)' }}
      className="flex-1 h-full relative focus:outline-none overflow-hidden"
    >
      <ReactFlow
        style={{ backgroundColor: 'var(--bg-base)' }}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={(changes) => {
          onNodesChange(changes);
          if (changes.getByType('position').length > 0 || changes.getByType('remove').length > 0) {
            markDirty();
          }
        }}
        onEdgesChange={(changes) => {
          onEdgesChange(changes);
          if (changes.getByType('remove').length > 0) {
            markDirty();
          }
        }}
        onConnect={handleConnect}
        onNodeDoubleClick={(_, node) => enterSubflowCanvas(node.id)}
        onEdgeClick={(_, edge) => {
          setEditingEdgeId(edge.id);
          setEdgeContractText(edge.data?.dataContract || '');
          setEdgeKind(edge.data?.kind === 'exception' ? 'exception' : 'flow');
        }}
        fitView
        deleteKeyCode={['Delete', 'Backspace']}
      >
        <Background bgColor="var(--bg-base)" color="var(--border-main)" gap={20} size={1} />
        <Controls />
        <MiniMap
          pannable
          zoomable
          style={{ backgroundColor: 'var(--bg-panel)' }}
          nodeColor={() => '#3b82f6'}
        />

        <Panel position="top-left" className="flex flex-wrap items-center gap-2">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs shadow-sm"
          >
            <Layers size={13} className="text-blue-400" />
            <span className="font-semibold">Main 主编排画布</span>
            <span style={{ color: 'var(--text-muted)' }} className="text-[11px] hidden sm:inline">
              · 连线设定上下游传参，双击卡片下钻搭建子流程组件
            </span>
          </div>

          <button
            type="button"
            onClick={handleAutoLayout}
            disabled={nodes.length === 0}
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border text-xs hover:opacity-90 disabled:opacity-40 shadow-sm"
          >
            <LayoutGrid size={13} />
            <span>自动排版</span>
          </button>

          <button
            type="button"
            onClick={() => void handleSaveMain()}
            disabled={!dirty}
            style={
              dirty
                ? undefined
                : {
                    backgroundColor: 'var(--bg-surface)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-muted)',
                  }
            }
            className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-medium shadow-sm ${
              dirty ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'border cursor-default'
            }`}
          >
            <Save size={13} />
            <span>{dirty ? '保存主画布*' : '已同步'}</span>
          </button>
        </Panel>
      </ReactFlow>

      {/* 连线参数传递契约快编浮窗 */}
      {editingEdgeId && (
        <div
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-main)',
            color: 'var(--text-primary)',
          }}
          className="absolute top-14 right-3 w-72 rounded-2xl border p-3.5 shadow-2xl z-20 space-y-2.5 text-xs"
        >
          <div className="flex items-center justify-between">
            <span className="font-bold inline-flex items-center gap-1.5">
              <GitBranch size={13} className="text-blue-400" />
              <span>上下游参数传递契约</span>
            </span>
            <button
              type="button"
              onClick={() => setEditingEdgeId(null)}
              className="text-gray-400 hover:text-white"
            >
              <X size={14} />
            </button>
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              连线类型
            </label>
            <select
              value={edgeKind}
              onChange={(e) => setEdgeKind(e.target.value === 'exception' ? 'exception' : 'flow')}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs"
            >
              <option value="flow">正常顺序流转 (flow)</option>
              <option value="exception">全局异常接管 (exception)</option>
            </select>
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              传递参数清单（如 work_date, source_file）
            </label>
            <input
              value={edgeContractText}
              onChange={(e) => setEdgeContractText(e.target.value)}
              placeholder="例如：env_ctx, target_excel_path"
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-blue-500"
            />
          </div>
          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={() => handleDeleteEdge(editingEdgeId)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-rose-400 hover:bg-rose-500/15"
            >
              <Trash2 size={12} />
              <span>删除连线</span>
            </button>
            <button
              type="button"
              onClick={handleApplyEdgeEdit}
              className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
            >
              应用修改
            </button>
          </div>
        </div>
      )}

      {/* 子流程职责与输入/输出契约弹窗 */}
      {editingSubflowId && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-xl max-h-[90vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden text-xs"
          >
            <div className="flex items-center justify-between">
              <span className="font-bold text-sm">编辑子流程职责与输入/输出契约</span>
              <button
                type="button"
                onClick={() => setEditingSubflowId(null)}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-3 pr-1">
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    层级编号
                  </label>
                  <select
                    value={sfLayerDraft}
                    onChange={(e) => setSfLayerDraft(e.target.value)}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-xl border px-2.5 py-2"
                  >
                    <option value="00">00 初始化与校验</option>
                    <option value="01">01 前置数据准备</option>
                    <option value="02">02 核心业务流程</option>
                    <option value="98">98 后置扩展钩子</option>
                    <option value="99">99 全局异常清理</option>
                  </select>
                </div>
                <div className="col-span-2">
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    子流程名称
                  </label>
                  <input
                    value={sfNameDraft}
                    onChange={(e) => setSfNameDraft(e.target.value)}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-xl border px-3 py-2 focus:outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                  该子流程干什么（职责备注）
                </label>
                <textarea
                  value={sfDescDraft}
                  onChange={(e) => setSfDescDraft(e.target.value)}
                  rows={2}
                  placeholder="清晰说明本子流程负责的业务步骤，后续下钻开发时 AI 将以此为边界..."
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-xl border px-3 py-2 focus:outline-none focus:border-blue-500"
                />
              </div>

              {/* 输入参数列表 */}
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className="rounded-xl border p-3 space-y-2"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-cyan-400">输入参数 (Inputs)</span>
                  <button
                    type="button"
                    onClick={() =>
                      setSfInputsDraft((prev) => [
                        ...prev,
                        { name: '', type: 'str', desc: '' },
                      ])
                    }
                    className="inline-flex items-center gap-1 text-[11px] text-blue-400 hover:underline"
                  >
                    <Plus size={12} />
                    <span>新增入参</span>
                  </button>
                </div>
                {sfInputsDraft.length === 0 ? (
                  <p style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                    暂无输入参数，点击右上角「新增入参」添加。
                  </p>
                ) : (
                  sfInputsDraft.map((item, idx) => (
                    <div key={`in_${idx}`} className="grid grid-cols-12 gap-1.5 items-center">
                      <input
                        value={item.name}
                        onChange={(e) =>
                          setSfInputsDraft((prev) =>
                            prev.map((p, i) => (i === idx ? { ...p, name: e.target.value } : p))
                          )
                        }
                        placeholder="参数名"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-4 rounded-lg border px-2 py-1 font-mono"
                      />
                      <input
                        value={item.type}
                        onChange={(e) =>
                          setSfInputsDraft((prev) =>
                            prev.map((p, i) => (i === idx ? { ...p, type: e.target.value } : p))
                          )
                        }
                        placeholder="类型(str/dict)"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-2 rounded-lg border px-2 py-1 font-mono"
                      />
                      <input
                        value={item.desc || ''}
                        onChange={(e) =>
                          setSfInputsDraft((prev) =>
                            prev.map((p, i) =>
                              i === idx ? { ...p, desc: e.target.value } : p
                            )
                          )
                        }
                        placeholder="业务说明"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-5 rounded-lg border px-2 py-1"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setSfInputsDraft((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="col-span-1 p-1 text-rose-400 hover:bg-rose-500/15 rounded"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  ))
                )}
              </div>

              {/* 输出参数列表 */}
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className="rounded-xl border p-3 space-y-2"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-emerald-400">输出参数 (Outputs)</span>
                  <button
                    type="button"
                    onClick={() =>
                      setSfOutputsDraft((prev) => [
                        ...prev,
                        { name: '', type: 'str', desc: '' },
                      ])
                    }
                    className="inline-flex items-center gap-1 text-[11px] text-blue-400 hover:underline"
                  >
                    <Plus size={12} />
                    <span>新增出参</span>
                  </button>
                </div>
                {sfOutputsDraft.length === 0 ? (
                  <p style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                    暂无输出参数，点击右上角「新增出参」添加。
                  </p>
                ) : (
                  sfOutputsDraft.map((item, idx) => (
                    <div key={`out_${idx}`} className="grid grid-cols-12 gap-1.5 items-center">
                      <input
                        value={item.name}
                        onChange={(e) =>
                          setSfOutputsDraft((prev) =>
                            prev.map((p, i) => (i === idx ? { ...p, name: e.target.value } : p))
                          )
                        }
                        placeholder="参数名"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-4 rounded-lg border px-2 py-1 font-mono"
                      />
                      <input
                        value={item.type}
                        onChange={(e) =>
                          setSfOutputsDraft((prev) =>
                            prev.map((p, i) => (i === idx ? { ...p, type: e.target.value } : p))
                          )
                        }
                        placeholder="类型(str/bool)"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-2 rounded-lg border px-2 py-1 font-mono"
                      />
                      <input
                        value={item.desc || ''}
                        onChange={(e) =>
                          setSfOutputsDraft((prev) =>
                            prev.map((p, i) =>
                              i === idx ? { ...p, desc: e.target.value } : p
                            )
                          )
                        }
                        placeholder="业务说明"
                        style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                        className="col-span-5 rounded-lg border px-2 py-1"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setSfOutputsDraft((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="col-span-1 p-1 text-rose-400 hover:bg-rose-500/15 rounded"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setEditingSubflowId(null)}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
              >
                取消
              </button>
              <button
                type="button"
                disabled={isSavingContract}
                onClick={() => void handleSaveContract()}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
              >
                {isSavingContract ? '保存中...' : '保存子流程契约'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
