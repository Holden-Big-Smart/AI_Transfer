// src/pages/RPAWorkbench/components/MainFlowCanvas.tsx
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Panel,
  Handle,
  Position,
  MarkerType,
  SelectionMode,
  addEdge,
  useNodesState,
  useEdgesState,
  type Node,
  type Edge,
  type NodeProps,
  type Connection,
  type OnSelectionChangeParams,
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
  Repeat,
  ShieldAlert,
  Clock,
  Terminal,
  Copy,
  Check,
  CheckSquare,
  Download,
  Play,
  Sparkles,
  Undo2,
  RefreshCw,
  ShieldCheck,
  Wrench,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import {
  normalizeSubflowName,
  type RpaMainFlow,
  type RpaMainFlowEdge,
  type RpaMainFlowNode,
  type RpaSubflowItem,
  type RpaSubflowParamContract,
} from '../../../types/rpa';

const LAYER_ACCENTS: Record<string, { badge: string; border: string }> = {
  '00': { badge: 'bg-sky-500/20 text-sky-400 border-sky-500/35', border: 'border-sky-500/45' },
  '01': { badge: 'bg-indigo-500/20 text-indigo-400 border-indigo-500/35', border: 'border-indigo-500/45' },
  '02': { badge: 'bg-blue-500/20 text-blue-400 border-blue-500/35', border: 'border-blue-500/50' },
  '98': { badge: 'bg-amber-500/20 text-amber-400 border-amber-500/35', border: 'border-amber-500/45' },
  '99': { badge: 'bg-rose-500/20 text-rose-400 border-rose-500/35', border: 'border-rose-500/45' },
};

const MAIN_LOGIC_PALETTE: Array<{
  type: string;
  title: string;
  badge: string;
  params: Record<string, unknown>;
}> = [
  {
    type: 'if',
    title: 'IF分支',
    badge: '分支',
    params: { conditions: [{ value: 'True', mode: 2, name: 'Condition 1' }] },
  },
  {
    type: 'for',
    title: 'For循环',
    badge: '循环',
    params: { array_item: 'range(1, 4, 1)', item: 'idx' },
  },
  {
    type: 'while',
    title: 'While循环',
    badge: '循环',
    params: { condition: 'True', mode: 2 },
  },
  {
    type: 'try',
    title: 'Try异常捕获',
    badge: '异常',
    params: {},
  },
  {
    type: 'sequence',
    title: '序列执行',
    badge: '序列',
    params: { count: 2 },
  },
  {
    type: 'wait',
    title: '等待时间',
    badge: '等待',
    params: { wait_time: '3' },
  },
  {
    type: 'log',
    title: '输出日志',
    badge: '日志',
    params: { outputs: [{ value: '"[Main] 主流程日志"', mode: 2, name: 'Output' }] },
  },
  {
    type: 'raise',
    title: '抛出异常',
    badge: '抛出',
    params: { raise_content: '主流程触发异常中断' },
  },
];

interface MainStartNodeData extends Record<string, unknown> {
  title: string;
}
type MainStartCanvasNode = Node<MainStartNodeData, 'mainStartNode'>;

interface MainSubflowNodeData extends Record<string, unknown> {
  subflow: RpaSubflowItem;
  isCopied?: boolean;
  onEnterSubflow: (subflowId: string) => void;
  onEditContract: (subflowId: string) => void;
  onCopySubflow: (subflowId: string) => void;
  onRemoveSubflow: (subflowId: string) => void;
}
type MainSubflowCanvasNode = Node<MainSubflowNodeData, 'mainSubflowNode'>;

interface MainLogicNodeData extends Record<string, unknown> {
  logicType: string;
  title: string;
  note: string;
  params: Record<string, unknown>;
}
type MainLogicCanvasNode = Node<MainLogicNodeData, 'mainLogicNode'>;

type AnyMainCanvasNode = MainStartCanvasNode | MainSubflowCanvasNode | MainLogicCanvasNode;

interface MainEdgeData extends Record<string, unknown> {
  dataContract: string;
  kind: 'flow' | 'exception';
}
type MainCanvasEdge = Edge<MainEdgeData>;

interface MainUndoSnapshot {
  nodes: AnyMainCanvasNode[];
  edges: MainCanvasEdge[];
}

function cloneMainSnapshot(
  curNodes: AnyMainCanvasNode[],
  curEdges: MainCanvasEdge[]
): MainUndoSnapshot {
  return {
    nodes: curNodes.map((n) => ({
      ...n,
      position: { x: n.position.x, y: n.position.y },
      data: { ...n.data },
    })) as AnyMainCanvasNode[],
    edges: curEdges.map((e) => ({
      ...e,
      style: e.style ? { ...e.style } : undefined,
      data: e.data ? { ...e.data } : undefined,
    })),
  };
}

function MainStartNode({ data, selected }: NodeProps<MainStartCanvasNode>) {
  return (
    <div
      className={`px-4 py-2 rounded-full border-2 border-emerald-500 bg-emerald-600/20 text-emerald-300 shadow-md flex items-center gap-2 select-none ${
        selected ? 'ring-2 ring-emerald-400/50' : ''
      }`}
      title="主流程起点（不可删除；编译时自动忽略，粘贴到艺赛旗后从设计器「开始」连出）"
    >
      <Play size={13} className="fill-emerald-400 text-emerald-400" />
      <span className="text-xs font-bold">{data.title || '开始'}</span>
      <Handle
        id="EPin_Flow_Out"
        type="source"
        position={Position.Right}
        className="!w-3 !h-3 !bg-emerald-400 !border-2 !border-white"
      />
    </div>
  );
}

function MainSubflowNode({ data, selected }: NodeProps<MainSubflowCanvasNode>) {
  const { subflow, isCopied, onEnterSubflow, onEditContract, onCopySubflow, onRemoveSubflow } = data;
  const accent = LAYER_ACCENTS[subflow.layer_code] || {
    badge: 'bg-slate-500/20 text-slate-300 border-slate-500/35',
    border: 'border-slate-500/45',
  };
  const innerNodes = Array.isArray(subflow.flow_ir?.nodes)
    ? subflow.flow_ir.nodes.filter((n) => n.type !== 'start')
    : [];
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
        id="EPin_Flow_In"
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
            title="内部可执行组件节点数"
          >
            {innerNodes.length} 节点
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
          {subflow.description || '暂未填写职责说明，可在弹窗编辑或由 AI 在 Main 画布自动规划'}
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
            </div>
          </div>
        </div>
      </div>

      {/* 底部操作栏（nodrag 防止误拖拽） */}
      <div
        style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)' }}
        className="px-2.5 py-2 border-t rounded-b-2xl flex items-center justify-between gap-1 nodrag nopan"
      >
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onEditContract(subflow.id);
            }}
            style={{ color: 'var(--text-secondary)', borderColor: 'var(--border-main)' }}
            className="inline-flex items-center gap-1 px-1.5 py-1 rounded-lg border text-[11px] hover:border-blue-500/50 hover:text-blue-400 transition-colors"
            title="编辑该子流程名称、职责备注与出入参契约"
          >
            <Edit3 size={11} />
            <span>契约</span>
          </button>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onCopySubflow(subflow.id);
            }}
            style={{ borderColor: isCopied ? 'rgba(16,185,129,0.5)' : 'var(--border-main)' }}
            className={`inline-flex items-center gap-1 px-1.5 py-1 rounded-lg border text-[11px] transition-colors ${
              isCopied
                ? 'bg-emerald-500/15 text-emerald-300'
                : 'text-emerald-400 hover:border-emerald-500/50 hover:bg-emerald-500/10'
            }`}
            title="先后复制子流程名称（非数字开头）与内部全部艺赛旗组件：第1次 Ctrl+V 贴名，第2次 Ctrl+V 贴组件"
          >
            {isCopied ? <Check size={11} /> : <Copy size={11} />}
            <span>{isCopied ? '已复制' : '复制'}</span>
          </button>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onRemoveSubflow(subflow.id);
            }}
            className="p-1 rounded-lg border border-transparent text-gray-400 hover:text-rose-400 hover:bg-rose-500/15 transition-colors"
            title="从画布移除该子流程（保存主画布后生效）"
          >
            <Trash2 size={12} />
          </button>
        </div>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onEnterSubflow(subflow.id);
          }}
          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-medium transition-colors shrink-0"
        >
          <span>进入子流程</span>
          <ArrowRight size={11} />
        </button>
      </div>

      <Handle
        id="EPin_Flow_Out"
        type="source"
        position={Position.Right}
        className="!w-3 !h-3 !bg-emerald-500 !border-2 !border-white"
      />
    </div>
  );
}

function getLogicVisual(logicType: string) {
  switch (logicType) {
    case 'if':
      return { icon: GitBranch, cls: 'text-amber-400 border-amber-500/50', badge: 'IF分支' };
    case 'for':
    case 'while':
    case 'sequence':
      return { icon: Repeat, cls: 'text-purple-400 border-purple-500/50', badge: logicType.toUpperCase() };
    case 'try':
    case 'raise':
      return { icon: ShieldAlert, cls: 'text-rose-400 border-rose-500/50', badge: logicType === 'try' ? '异常' : '抛出' };
    case 'wait':
      return { icon: Clock, cls: 'text-cyan-400 border-cyan-500/50', badge: '等待' };
    case 'log':
      return { icon: Terminal, cls: 'text-emerald-400 border-emerald-500/50', badge: '日志' };
    default:
      return { icon: GitBranch, cls: 'text-blue-400 border-blue-500/50', badge: logicType };
  }
}

function MainLogicNode({ data, selected }: NodeProps<MainLogicCanvasNode>) {
  const { logicType, title, note, params } = data;
  const visual = getLogicVisual(logicType);
  const Icon = visual.icon;
  const isIf = logicType === 'if';
  const isTry = logicType === 'try';
  const isLoop = logicType === 'for' || logicType === 'while';
  const isRaise = logicType === 'raise';

  return (
    <div
      style={{ backgroundColor: 'var(--bg-surface)', color: 'var(--text-primary)' }}
      className={`min-w-[210px] max-w-[240px] rounded-xl border-2 px-3 py-2.5 shadow-lg ${
        selected ? 'border-blue-500 ring-2 ring-blue-500/30' : visual.cls.split(' ')[1]
      }`}
    >
      <Handle
        id="EPin_Flow_In"
        type="target"
        position={Position.Left}
        className="!w-2.5 !h-2.5 !bg-blue-400 !border-2 !border-white"
      />

      <div className="flex items-center justify-between gap-2 mb-1">
        <div className="flex items-center gap-1.5 min-w-0">
          <Icon size={13} className={`${visual.cls.split(' ')[0]} shrink-0`} />
          <span className="text-xs font-semibold truncate">{title}</span>
        </div>
        <span
          style={{ backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }}
          className="text-[10px] px-1.5 py-0.5 rounded font-mono shrink-0"
        >
          {visual.badge}
        </span>
      </div>

      {note ? (
        <p style={{ color: 'var(--text-muted)' }} className="text-[11px] truncate">
          {note}
        </p>
      ) : (
        <p style={{ color: 'var(--text-muted)' }} className="text-[10px] font-mono truncate">
          {isIf && Array.isArray(params?.conditions)
            ? `条件: ${String((params.conditions[0] as Record<string, unknown>)?.value || 'True')}`
            : isLoop
              ? String(params?.array_item || params?.condition || '')
              : '点击编辑逻辑属性'}
        </p>
      )}

      {isIf ? (
        <>
          <div className="mt-1.5 pt-1 border-t border-gray-700/35 space-y-0.5 text-[10px] text-right pr-1">
            <div className="text-blue-400">继续 ●</div>
            <div className="text-emerald-400">为真时 ●</div>
            <div className="text-rose-400">为假时 ●</div>
          </div>
          <Handle
            id="EPin_Flow_Out"
            type="source"
            position={Position.Right}
            style={{ top: '56%', background: '#60a5fa', width: 9, height: 9 }}
            title="IF 分支结束后继续主干 (EPin_Flow_Out)"
          />
          <Handle
            id="EPin_Sub_Out|1"
            type="source"
            position={Position.Right}
            style={{ top: '73%', background: '#22c55e', width: 9, height: 9 }}
            title="条件为真 (为真时)"
          />
          <Handle
            id="EPin_Sub_Out|2"
            type="source"
            position={Position.Right}
            style={{ top: '89%', background: '#f43f5e', width: 9, height: 9 }}
            title="条件为假 (为假时)"
          />
        </>
      ) : isTry ? (
        <>
          <div className="mt-1.5 pt-1 border-t border-gray-700/35 space-y-0.5 text-[10px] text-right pr-1">
            <div className="text-emerald-400">开始过程 ●</div>
            <div className="text-rose-400">异常过程 ●</div>
            <div className="text-sky-400">结束过程 ●</div>
          </div>
          <Handle
            id="EPin_Flow_Out1"
            type="source"
            position={Position.Right}
            style={{ top: '57%', background: '#22c55e', width: 9, height: 9 }}
            title="开始过程 (Try 主体)"
          />
          <Handle
            id="EPin_Flow_Out2"
            type="source"
            position={Position.Right}
            style={{ top: '73%', background: '#f43f5e', width: 9, height: 9 }}
            title="异常过程 (Catch 异常捕获)"
          />
          <Handle
            id="EPin_Flow_Out3"
            type="source"
            position={Position.Right}
            style={{ top: '89%', background: '#38bdf8', width: 9, height: 9 }}
            title="结束过程 (Finally 收尾)"
          />
        </>
      ) : isLoop ? (
        <>
          <Handle
            id="EPin_Sub_Out1"
            type="source"
            position={Position.Right}
            style={{ top: '34%', background: '#a855f7', width: 9, height: 9 }}
            title="循环体"
          />
          <Handle
            id="EPin_Sub_Out2"
            type="source"
            position={Position.Right}
            style={{ top: '72%', background: '#60a5fa', width: 9, height: 9 }}
            title="循环结束"
          />
        </>
      ) : !isRaise ? (
        <Handle
          id="EPin_Flow_Out"
          type="source"
          position={Position.Right}
          className="!w-2.5 !h-2.5 !bg-emerald-400 !border-2 !border-white"
        />
      ) : null}
    </div>
  );
}

const nodeTypes = {
  mainStartNode: MainStartNode,
  mainSubflowNode: MainSubflowNode,
  mainLogicNode: MainLogicNode,
};

function autoLayoutMain(nodes: AnyMainCanvasNode[], edges: MainCanvasEdge[]): AnyMainCanvasNode[] {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', ranksep: 100, nodesep: 65 });

  for (const n of nodes) {
    const dims =
      n.type === 'mainStartNode'
        ? { width: 100, height: 42 }
        : n.type === 'mainLogicNode'
          ? { width: 225, height: 85 }
          : { width: 290, height: 175 };
    g.setNode(n.id, dims);
  }
  for (const e of edges) {
    g.setEdge(e.source, e.target);
  }
  dagre.layout(g);

  return nodes.map((n) => {
    const pos = g.node(n.id);
    if (!pos) return n;
    const hw = n.type === 'mainStartNode' ? 50 : n.type === 'mainLogicNode' ? 112 : 145;
    const hh = n.type === 'mainStartNode' ? 21 : n.type === 'mainLogicNode' ? 42 : 87;
    return {
      ...n,
      position: {
        x: Math.round(pos.x - hw),
        y: Math.round(pos.y - hh),
      },
    };
  });
}

function buildMainNodes(
  subflows: RpaSubflowItem[],
  mainFlow: RpaMainFlow | undefined,
  onEnterSubflow: (subflowId: string) => void,
  onEditContract: (subflowId: string) => void,
  onCopySubflow: (subflowId: string) => void,
  onRemoveSubflow: (subflowId: string) => void
): AnyMainCanvasNode[] {
  const sfById = new Map(subflows.map((s) => [s.id, s]));
  const rawNodes = Array.isArray(mainFlow?.nodes) ? mainFlow.nodes : [];

  if (rawNodes.length === 0) {
    const list: AnyMainCanvasNode[] = [
      {
        id: 'start',
        type: 'mainStartNode',
        deletable: false,
        position: { x: 20, y: 145 },
        data: { title: '开始' },
      },
    ];
    subflows.forEach((sf, idx) => {
      list.push({
        id: sf.id,
        type: 'mainSubflowNode',
        position: sf.layer_code === '99' ? { x: 420, y: 360 } : { x: 220 + idx * 340, y: 120 },
        data: { subflow: sf, isCopied: false, onEnterSubflow, onEditContract, onCopySubflow, onRemoveSubflow },
      });
    });
    return list;
  }

  const out: AnyMainCanvasNode[] = [];
  let hasStart = false;
  for (const mn of rawNodes) {
    const kind = mn.node_kind || (mn.type === 'start' ? 'start' : mn.subflow_id ? 'subflow' : 'logic');
    if (kind === 'start') {
      if (hasStart) continue;
      hasStart = true;
      out.push({
        id: mn.id || 'start',
        type: 'mainStartNode',
        deletable: false,
        position: mn.pos || { x: 20, y: 145 },
        data: { title: mn.title || '开始' },
      });
    } else if (kind === 'logic') {
      out.push({
        id: mn.id,
        type: 'mainLogicNode',
        position: mn.pos || { x: 260, y: 140 },
        data: {
          logicType: mn.type || 'if',
          title: mn.title || '逻辑节点',
          note: mn.note || '',
          params: mn.params || {},
        },
      });
    } else {
      const sf = mn.subflow_id ? sfById.get(mn.subflow_id) : undefined;
      if (!sf) continue;
      out.push({
        id: sf.id,
        type: 'mainSubflowNode',
        position: mn.pos || { x: 220, y: 130 },
        data: {
          subflow: sf,
          isCopied: false,
          onEnterSubflow,
          onEditContract,
          onCopySubflow,
          onRemoveSubflow,
        },
      });
    }
  }

  if (!hasStart) {
    out.unshift({
      id: 'start',
      type: 'mainStartNode',
      deletable: false,
      position: { x: 20, y: 145 },
      data: { title: '开始' },
    });
  }
  return out;
}

function normalizeMainSourcePin(logicType: string, rawPin: string, isExc: boolean): string {
  const pin = String(rawPin || '').trim();
  const low = pin.toLowerCase();
  const lt = String(logicType || '').trim().toLowerCase();
  if (lt === 'if') {
    if (pin === 'EPin_Flow_Out' || ['flow_out', 'continue', 'next', 'after', 'epin_flow_out'].includes(low)) {
      return 'EPin_Flow_Out';
    }
    if (pin === 'EPin_Sub_Out|1' || ['true', 'yes', 'then', '1', 'epin_sub_out1', 'epin_flow_out1'].includes(low)) {
      return 'EPin_Sub_Out|1';
    }
    if (pin === 'EPin_Sub_Out|2' || ['false', 'no', 'else', '2', 'epin_sub_out2', 'epin_flow_out2'].includes(low)) {
      return 'EPin_Sub_Out|2';
    }
    return isExc ? 'EPin_Sub_Out|2' : 'EPin_Sub_Out|1';
  }
  if (lt === 'try') {
    if (pin === 'EPin_Flow_Out1' || pin === 'EPin_Flow_Out2' || pin === 'EPin_Flow_Out3') return pin;
    if (['catch', 'except', 'exception', 'error', '2', 'false', 'epin_sub_out|2', 'epin_sub_out2'].includes(low)) {
      return 'EPin_Flow_Out2';
    }
    if (['finally', 'end', '3', 'epin_sub_out|3', 'epin_sub_out3'].includes(low)) {
      return 'EPin_Flow_Out3';
    }
    return isExc ? 'EPin_Flow_Out2' : 'EPin_Flow_Out1';
  }
  if (lt === 'for' || lt === 'while') {
    if (pin === 'EPin_Sub_Out1' || pin === 'EPin_Sub_Out2') return pin;
    if (['done', 'after', 'exit', '2', 'false', 'epin_sub_out|2', 'epin_flow_out2'].includes(low)) {
      return 'EPin_Sub_Out2';
    }
    return 'EPin_Sub_Out1';
  }
  return 'EPin_Flow_Out';
}

function buildMainEdges(
  mainFlow: RpaMainFlow | undefined,
  nodes: AnyMainCanvasNode[]
): MainCanvasEdge[] {
  const validNodeIds = new Set(nodes.map((n) => n.id));
  const aliasMap = new Map<string, string>();
  const nodeTypeById = new Map<string, string>();
  for (const n of nodes) {
    aliasMap.set(n.id, n.id);
    aliasMap.set(`m_${n.id}`, n.id);
    if (n.type === 'mainStartNode') {
      nodeTypeById.set(n.id, 'start');
    } else if (n.type === 'mainLogicNode') {
      nodeTypeById.set(n.id, String(n.data.logicType || 'if'));
    } else {
      nodeTypeById.set(n.id, 'subflow');
    }
  }
  const rawEdges = mainFlow?.edges || [];
  const edges: MainCanvasEdge[] = [];
  const seenEdgeIds = new Set<string>();
  rawEdges.forEach((e, idx) => {
    const rawSrc = e.source || e.source_subflow_id || '';
    const rawTgt = e.target || e.target_subflow_id || '';
    const src = aliasMap.get(rawSrc) || rawSrc;
    const tgt = aliasMap.get(rawTgt) || rawTgt;
    if (!validNodeIds.has(src) || !validNodeIds.has(tgt) || src === tgt) {
      return;
    }
    const isExc = e.kind === 'exception';
    const contract = e.data_contract || '';
    const srcType = nodeTypeById.get(src) || 'subflow';
    const srcPin = normalizeMainSourcePin(srcType, e.source_pin || '', isExc);
    const rawTgtPin = String(e.target_pin || '').trim();
    const tgtPin =
      !rawTgtPin || ['flow_in', 'in', 'input', 'epin_flow_in'].includes(rawTgtPin.toLowerCase()) || !rawTgtPin.startsWith('EPin_')
        ? 'EPin_Flow_In'
        : rawTgtPin;
    const pinPrefix =
      srcPin === 'EPin_Sub_Out|1'
        ? '[真] '
        : srcPin === 'EPin_Sub_Out|2'
          ? '[假] '
          : srcPin === 'EPin_Flow_Out1'
            ? '[正常] '
            : srcPin === 'EPin_Flow_Out2'
              ? '[异常] '
              : srcPin === 'EPin_Flow_Out3'
                ? '[结束] '
                : '';
    const baseEdgeId = e.id || `main_e_${idx}_${src}_${tgt}`;
    const safeEdgeId = seenEdgeIds.has(baseEdgeId) ? `${baseEdgeId}__${idx}` : baseEdgeId;
    seenEdgeIds.add(safeEdgeId);
    edges.push({
      id: safeEdgeId,
      source: src,
      sourceHandle: srcPin,
      target: tgt,
      targetHandle: tgtPin,
      label: `${pinPrefix}${contract || (isExc ? '异常捕获转交' : '顺序流转')}`,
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
    });
  });
  return edges;
}

export default function MainFlowCanvas() {
  const {
    detail,
    selectedNodeIds,
    canvasRenderNonce,
    isPrecompiling,
    lastPrecompileReport,
    setSelectedNodeIds,
    enterSubflowCanvas,
    saveMainFlow,
    refreshCanvasFromServer,
    runPrecompileCheck,
    clearPrecompileReport,
    sendChat,
    updateSubflowContract,
    copySubflowNameAndFlowCopy,
    exportCurrentProjectBundle,
    triggerAiModifySelection,
    showToast,
  } = useRpaStore();

  const [paletteOpen, setPaletteOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem('rpa_main_palette_open') !== '0';
    } catch {
      return true;
    }
  });
  const togglePaletteOpen = () => {
    setPaletteOpen((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('rpa_main_palette_open', next ? '1' : '0');
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const scopeKey = detail?.project.id || '';

  const mainFlow = detail?.project.main_flow;
  const subflows = useMemo(() => detail?.subflows || [], [detail?.subflows]);

  const [nodes, setNodes, onNodesChange] = useNodesState<AnyMainCanvasNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<MainCanvasEdge>([]);
  const [selectedEdgeIds, setSelectedEdgeIds] = useState<string[]>([]);
  const [dirtyForMain, setDirtyForMain] = useState<RpaMainFlow | undefined>(undefined);
  const dirty = Boolean(dirtyForMain && dirtyForMain === mainFlow);

  // 编辑边参数传递契约
  const [editingEdgeId, setEditingEdgeId] = useState<string | null>(null);
  const [edgeContractText, setEdgeContractText] = useState('');
  const [edgeKind, setEdgeKind] = useState<'flow' | 'exception'>('flow');

  // 编辑主画布逻辑节点属性
  const [editingLogicId, setEditingLogicId] = useState<string | null>(null);
  const [logicTitle, setLogicTitle] = useState('');
  const [logicNote, setLogicNote] = useState('');
  const [logicParamsJson, setLogicParamsJson] = useState('{}');

  // 编辑子流程职责与输入/输出契约弹窗
  const [editingSubflowId, setEditingSubflowId] = useState<string | null>(null);
  const [sfNameDraft, setSfNameDraft] = useState('');
  const [sfLayerDraft, setSfLayerDraft] = useState('02');
  const [sfDescDraft, setSfDescDraft] = useState('');
  const [sfInputsDraft, setSfInputsDraft] = useState<RpaSubflowParamContract[]>([]);
  const [sfOutputsDraft, setSfOutputsDraft] = useState<RpaSubflowParamContract[]>([]);
  const [isSavingContract, setIsSavingContract] = useState(false);

  const containerRef = useRef<HTMLDivElement>(null);
  const nodesRef = useRef<AnyMainCanvasNode[]>(nodes);
  const edgesRef = useRef<MainCanvasEdge[]>(edges);
  useEffect(() => {
    nodesRef.current = nodes;
    edgesRef.current = edges;
  }, [nodes, edges]);

  const historyRef = useRef<MainUndoSnapshot[]>([]);
  const historyScopeRef = useRef<string>('');
  const [undoState, setUndoState] = useState<{ scopeKey: string; count: number }>({
    scopeKey: '',
    count: 0,
  });
  const undoCount = undoState.scopeKey === scopeKey ? undoState.count : 0;

  const markDirty = useCallback(() => {
    setDirtyForMain(mainFlow || { nodes: [], edges: [] });
  }, [mainFlow]);

  const pushUndoSnapshot = useCallback(
    (curNodes: AnyMainCanvasNode[], curEdges: MainCanvasEdge[]) => {
      if (historyScopeRef.current !== scopeKey) {
        historyRef.current = [];
        historyScopeRef.current = scopeKey;
      }
      const stack = historyRef.current;
      stack.push(cloneMainSnapshot(curNodes, curEdges));
      if (stack.length > 50) {
        stack.shift();
      }
      setUndoState({ scopeKey, count: stack.length });
    },
    [scopeKey]
  );

  const handleUndo = useCallback(() => {
    if (historyScopeRef.current !== scopeKey || historyRef.current.length === 0) {
      return;
    }
    const snap = historyRef.current.pop();
    if (!snap) return;
    setUndoState({ scopeKey, count: historyRef.current.length });
    setNodes(snap.nodes);
    setEdges(snap.edges);
    setEditingEdgeId(null);
    setEditingLogicId(null);
    markDirty();
    showToast(
      'ok',
      historyRef.current.length > 0
        ? `已撤销上一步操作（还可撤销 ${historyRef.current.length} 步）`
        : '已撤销上一步操作'
    );
  }, [scopeKey, setNodes, setEdges, markDirty, showToast]);

  const handleCopySubflowCard = useCallback(
    (subflowId: string) => {
      void copySubflowNameAndFlowCopy(subflowId).then((ok) => {
        if (!ok) return;
        setNodes((prev) =>
          prev.map((n) =>
            n.type === 'mainSubflowNode' && n.id === subflowId
              ? { ...n, data: { ...n.data, isCopied: true } }
              : n
          )
        );
        window.setTimeout(() => {
          setNodes((prev) =>
            prev.map((n) =>
              n.type === 'mainSubflowNode' && n.id === subflowId
                ? { ...n, data: { ...n.data, isCopied: false } }
                : n
            )
          );
        }, 1800);
      });
    },
    [copySubflowNameAndFlowCopy, setNodes]
  );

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

  const handleRemoveSubflowFromCanvas = useCallback(
    (subflowId: string) => {
      const curNodes = nodesRef.current;
      const curEdges = edgesRef.current;
      const remainingSubflows = curNodes.filter(
        (n) => n.type === 'mainSubflowNode' && n.id !== subflowId
      );
      if (remainingSubflows.length === 0) {
        showToast('err', '主画布至少需要保留 1 个子流程，无法全部删除');
        return;
      }
      pushUndoSnapshot(curNodes, curEdges);
      setNodes((prev) => prev.filter((n) => n.id !== subflowId));
      setEdges((ePrev) => ePrev.filter((e) => e.source !== subflowId && e.target !== subflowId));
      markDirty();
    },
    [pushUndoSnapshot, setNodes, setEdges, markDirty, showToast]
  );

  useEffect(() => {
    const builtNodes = buildMainNodes(
      subflows,
      mainFlow,
      enterSubflowCanvas,
      handleOpenContractModal,
      handleCopySubflowCard,
      handleRemoveSubflowFromCanvas
    );
    setNodes(builtNodes);
    setEdges(buildMainEdges(mainFlow, builtNodes));
  }, [
    subflows,
    mainFlow,
    canvasRenderNonce,
    enterSubflowCanvas,
    handleOpenContractModal,
    handleCopySubflowCard,
    handleRemoveSubflowFromCanvas,
    setNodes,
    setEdges,
  ]);

  const undoRef = useRef(handleUndo);
  useEffect(() => {
    undoRef.current = handleUndo;
  }, [handleUndo]);

  const editingSubflowOpenRef = useRef(false);
  useEffect(() => {
    editingSubflowOpenRef.current = Boolean(editingSubflowId);
  }, [editingSubflowId]);

  useEffect(() => {
    const onWindowKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z') {
        return;
      }
      if (editingSubflowOpenRef.current) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase() || '';
      if (
        tag === 'input' ||
        tag === 'textarea' ||
        tag === 'select' ||
        target?.isContentEditable ||
        Boolean(target?.closest('.cm-editor'))
      ) {
        return;
      }
      e.preventDefault();
      undoRef.current();
    };
    window.addEventListener('keydown', onWindowKeyDown);
    return () => window.removeEventListener('keydown', onWindowKeyDown);
  }, []);

  const buildMainFlowPayload = useCallback(
    (curNodes: AnyMainCanvasNode[], curEdges: MainCanvasEdge[]): RpaMainFlow => {
      const mainNodes: RpaMainFlowNode[] = curNodes.map((n) => {
        const pos = {
          x: Math.round(n.position.x),
          y: Math.round(n.position.y),
        };
        if (n.type === 'mainStartNode') {
          return {
            id: n.id || 'start',
            node_kind: 'start',
            type: 'start',
            title: n.data.title || '开始',
            pos,
          };
        }
        if (n.type === 'mainLogicNode') {
          return {
            id: n.id,
            node_kind: 'logic',
            type: n.data.logicType,
            title: n.data.title,
            note: n.data.note,
            params: n.data.params,
            pos,
          };
        }
        return {
          id: n.id,
          node_kind: 'subflow',
          subflow_id: n.data.subflow.id,
          pos,
        };
      });

      const mainEdges: RpaMainFlowEdge[] = curEdges.map((e, idx) => ({
        id: e.id || `me_${idx + 1}`,
        source: e.source,
        target: e.target,
        source_subflow_id: e.source,
        target_subflow_id: e.target,
        source_pin: e.sourceHandle || 'EPin_Flow_Out',
        target_pin: e.targetHandle || 'EPin_Flow_In',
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
    const sfCount = nodes.filter((n) => n.type === 'mainSubflowNode').length;
    if (sfCount === 0) {
      showToast('err', '主画布至少需要保留 1 个子流程');
      return;
    }
    await saveMainFlow(buildMainFlowPayload(nodes, edges), false, true);
    setDirtyForMain(undefined);
  };

  const handleAutoLayout = () => {
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => autoLayoutMain(prev, edges));
    markDirty();
  };

  const handleSelectAllNodes = useCallback(() => {
    setNodes((prev) => prev.map((n) => ({ ...n, selected: true })));
    setSelectedNodeIds(nodes.map((n) => n.id));
  }, [nodes, setNodes, setSelectedNodeIds]);

  const handleSelectionChange = useCallback(
    ({ nodes: selNodes, edges: selEdges }: OnSelectionChangeParams) => {
      setSelectedNodeIds(selNodes.map((n) => n.id));
      setSelectedEdgeIds(selEdges.map((e) => e.id));
    },
    [setSelectedNodeIds]
  );

  const handleDeleteSelected = useCallback(() => {
    const delNodeIds = selectedNodeIds.filter((id) => id !== 'start');
    const delEdgeIds = [...selectedEdgeIds];
    if (delNodeIds.length === 0 && delEdgeIds.length === 0) {
      if (selectedNodeIds.includes('start')) {
        showToast('err', '「开始」节点为流程起点，不可删除');
      }
      return;
    }
    const delNodeSet = new Set(delNodeIds);
    const delEdgeSet = new Set(delEdgeIds);
    const removingSubflows = nodes.some((n) => n.type === 'mainSubflowNode' && delNodeSet.has(n.id));
    const remainSubflows = nodes.filter(
      (n) => n.type === 'mainSubflowNode' && !delNodeSet.has(n.id)
    );
    if (removingSubflows && remainSubflows.length === 0) {
      showToast('err', '主画布至少需要保留 1 个子流程，无法全部删除');
      return;
    }
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => prev.filter((n) => !delNodeSet.has(n.id)));
    setEdges((prev) =>
      prev.filter(
        (e) => !delEdgeSet.has(e.id) && !delNodeSet.has(e.source) && !delNodeSet.has(e.target)
      )
    );
    if (editingLogicId && delNodeSet.has(editingLogicId)) setEditingLogicId(null);
    if (editingEdgeId && delEdgeSet.has(editingEdgeId)) setEditingEdgeId(null);
    setSelectedNodeIds([]);
    setSelectedEdgeIds([]);
    markDirty();
  }, [
    selectedNodeIds,
    selectedEdgeIds,
    nodes,
    edges,
    pushUndoSnapshot,
    setNodes,
    setEdges,
    editingLogicId,
    editingEdgeId,
    setSelectedNodeIds,
    markDirty,
    showToast,
  ]);

  const handleAddLogicNode = (tpl: (typeof MAIN_LOGIC_PALETTE)[number]) => {
    const existingIds = new Set(nodes.map((n) => n.id));
    let k = nodes.filter((n) => n.type === 'mainLogicNode').length + 1;
    let newId = `logic_${k}`;
    while (existingIds.has(newId)) {
      k += 1;
      newId = `logic_${k}`;
    }
    const newNode: MainLogicCanvasNode = {
      id: newId,
      type: 'mainLogicNode',
      position: { x: 240 + (k % 4) * 180, y: 260 + Math.floor(k / 4) * 110 },
      data: {
        logicType: tpl.type,
        title: tpl.title,
        note: '',
        params: JSON.parse(JSON.stringify(tpl.params)) as Record<string, unknown>,
      },
    };
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => [...prev, newNode]);
    markDirty();
  };

  const handleApplyLogicEdit = () => {
    if (!editingLogicId) return;
    let parsedParams: Record<string, unknown> = {};
    try {
      const obj = JSON.parse(logicParamsJson || '{}');
      if (obj && typeof obj === 'object') parsedParams = obj as Record<string, unknown>;
    } catch {
      showToast('err', '节点 params JSON 格式不合法');
      return;
    }
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) =>
      prev.map((n) => {
        if (n.id !== editingLogicId || n.type !== 'mainLogicNode') return n;
        return {
          ...n,
          data: {
            ...n.data,
            title: logicTitle.trim() || n.data.title,
            note: logicNote,
            params: parsedParams,
          },
        };
      })
    );
    markDirty();
    setEditingLogicId(null);
  };

  const handleDeleteLogicNode = (nodeId: string) => {
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => prev.filter((n) => n.id !== nodeId));
    setEdges((prev) => prev.filter((e) => e.source !== nodeId && e.target !== nodeId));
    markDirty();
    if (editingLogicId === nodeId) setEditingLogicId(null);
  };

  const handleConnect = useCallback(
    (connection: Connection) => {
      if (!connection.source || !connection.target || connection.source === connection.target) {
        return;
      }
      pushUndoSnapshot(nodes, edges);
      const srcSf = subflows.find((s) => s.id === connection.source);
      const dstSf = subflows.find((s) => s.id === connection.target);
      const outNames = (srcSf?.outputs || []).map((o) => o.name).filter(Boolean);
      const inNames = (dstSf?.inputs || []).map((i) => i.name).filter(Boolean);
      const autoContract =
        connection.source === 'start'
          ? '流程启动'
          : outNames.length > 0
            ? outNames.join(', ')
            : inNames.length > 0
              ? inNames.join(', ')
              : '顺序流转';

      const newEdge: MainCanvasEdge = {
        id: `main_e_${Date.now()}_${connection.source}_${connection.target}`,
        source: connection.source,
        sourceHandle: connection.sourceHandle || 'EPin_Flow_Out',
        target: connection.target,
        targetHandle: connection.targetHandle || 'EPin_Flow_In',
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
    [nodes, edges, pushUndoSnapshot, subflows, setEdges, markDirty]
  );

  const handleApplyEdgeEdit = () => {
    if (!editingEdgeId) return;
    pushUndoSnapshot(nodes, edges);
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
    pushUndoSnapshot(nodes, edges);
    setEdges((prev) => prev.filter((e) => e.id !== edgeId));
    markDirty();
    if (editingEdgeId === edgeId) setEditingEdgeId(null);
  };

  const handleSaveContract = async () => {
    if (!editingSubflowId) return;
    const cleanName = normalizeSubflowName(sfNameDraft.trim(), sfLayerDraft);
    if (!sfNameDraft.trim()) {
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

  const nonStartSelectedIds = selectedNodeIds.filter((id) => id !== 'start');

  return (
    <div
      ref={containerRef}
      tabIndex={0}
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
          const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase() || '';
          if (tag !== 'input' && tag !== 'textarea') {
            e.preventDefault();
            handleSelectAllNodes();
          }
        }
      }}
      onContextMenu={(e) => e.preventDefault()}
      style={{ backgroundColor: 'var(--bg-base)' }}
      className="flex-1 h-full relative focus:outline-none overflow-hidden"
    >
      <ReactFlow
        key={`main_${detail?.project.id || 'none'}_${canvasRenderNonce}`}
        style={{ backgroundColor: 'var(--bg-base)' }}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        panOnDrag={[2]}
        selectionOnDrag
        selectionMode={SelectionMode.Partial}
        onPaneContextMenu={(e) => e.preventDefault()}
        onNodeDragStart={() => pushUndoSnapshot(nodes, edges)}
        onSelectionChange={handleSelectionChange}
        onNodesChange={(changes) => {
          const removeChanges = changes.getByType('remove');
          if (removeChanges.length > 0) {
            const currentNodes = nodes;
            const removingStart = removeChanges.some((c) => c.id === 'start');
            if (removingStart) {
              showToast('err', '「开始」节点为流程起点，不可删除');
              return;
            }
            const removedSet = new Set(removeChanges.map((c) => c.id));
            const remainSubflows = currentNodes.filter(
              (n) => n.type === 'mainSubflowNode' && !removedSet.has(n.id)
            );
            if (
              currentNodes.some((n) => n.type === 'mainSubflowNode' && removedSet.has(n.id)) &&
              remainSubflows.length === 0
            ) {
              showToast('err', '主画布至少需要保留 1 个子流程');
              return;
            }
            pushUndoSnapshot(nodes, edges);
            markDirty();
          }
          onNodesChange(changes);
          if (changes.getByType('position').length > 0) {
            markDirty();
          }
        }}
        onEdgesChange={(changes) => {
          if (changes.getByType('remove').length > 0) {
            pushUndoSnapshot(nodes, edges);
            markDirty();
          }
          onEdgesChange(changes);
        }}
        onConnect={handleConnect}
        onNodeClick={(_, node) => {
          setEditingEdgeId(null);
          if (node.type === 'mainLogicNode') {
            setEditingLogicId(node.id);
            setLogicTitle(node.data.title || '');
            setLogicNote(node.data.note || '');
            setLogicParamsJson(JSON.stringify(node.data.params || {}, null, 2));
          } else {
            setEditingLogicId(null);
          }
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.type === 'mainSubflowNode') {
            enterSubflowCanvas(node.id);
          }
        }}
        onEdgeClick={(_, edge) => {
          setEditingLogicId(null);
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
          nodeColor={(n) =>
            n.type === 'mainStartNode'
              ? '#10b981'
              : n.type === 'mainLogicNode'
                ? '#f59e0b'
                : '#3b82f6'
          }
        />

        <Panel position="top-left" className="flex flex-col items-start gap-1.5 max-w-[92%]">
          <div className="flex flex-wrap items-center gap-1.5">
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-primary)',
              }}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border text-xs shadow-sm"
              title="左键框选 / 右键拖动画布 / Ctrl+Z 撤销 / 双击进入"
            >
              <Layers size={13} className="text-blue-400" />
              <span className="font-semibold">Main</span>
            </div>

            {nonStartSelectedIds.length > 0 && (
              <button
                type="button"
                onClick={triggerAiModifySelection}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-medium shadow-md"
                title="将当前框选的子流程/逻辑节点作为定向范围交由左侧 AI 修改"
              >
                <Sparkles size={12} />
                <span>AI 修改({nonStartSelectedIds.length})</span>
              </button>
            )}

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleSelectAllNodes}
                disabled={nodes.length === 0}
                aria-label="全选节点"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-40"
              >
                <CheckSquare size={13} className="text-sky-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                全选节点 (Ctrl+A)
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleAutoLayout}
                disabled={nodes.length === 0}
                aria-label="自动排版"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-40"
              >
                <LayoutGrid size={13} />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                自动排版
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={() => void refreshCanvasFromServer()}
                aria-label="刷新画布"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
              >
                <RefreshCw size={13} className="text-cyan-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                从服务端刷新并重绘主画布
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                disabled={isPrecompiling}
                onClick={() => void runPrecompileCheck()}
                aria-label="预编译检查"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-40"
              >
                <ShieldCheck size={13} className={isPrecompiling ? 'animate-pulse text-amber-400' : 'text-emerald-400'} />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                {isPrecompiling ? '正在预编译检查...' : '确定性预编译检查 (0-Token)'}
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleUndo}
                disabled={undoCount === 0}
                aria-label="撤销"
                className="theme-switch-btn relative w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-40"
              >
                <Undo2 size={13} />
                {undoCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[13px] h-[13px] px-0.5 rounded-full bg-blue-600 text-white text-[8.5px] font-mono leading-[13px] text-center">
                    {undoCount > 9 ? '9+' : undoCount}
                  </span>
                )}
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                撤销画布操作 (Ctrl+Z)
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleDeleteSelected}
                disabled={nonStartSelectedIds.length === 0 && selectedEdgeIds.length === 0}
                aria-label="删除选中"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-35 hover:text-rose-400"
              >
                <Trash2 size={13} className="text-rose-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                删除选中节点/连线 ({nonStartSelectedIds.length + selectedEdgeIds.length})
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={() => void exportCurrentProjectBundle()}
                aria-label="导出工程"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
              >
                <Download size={13} className="text-emerald-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                导出完整工程 (.json)
              </div>
            </div>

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
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium shadow-sm ${
                dirty ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'border cursor-default'
              }`}
            >
              <Save size={12} />
              <span>{dirty ? '保存*' : '已同步'}</span>
            </button>
          </div>

          {lastPrecompileReport && !lastPrecompileReport.passed && (
            <div
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'rgba(244, 63, 94, 0.45)' }}
              className="rounded-xl border px-3 py-2 shadow-lg max-w-lg text-[11px] space-y-1.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-rose-400">
                  预编译检查发现 {lastPrecompileReport.error_count} 个错误 / {lastPrecompileReport.warning_count} 个告警
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      const prompt =
                        lastPrecompileReport.fix_prompt ||
                        '请修复预编译检查发现的语法或连线问题';
                      clearPrecompileReport();
                      void sendChat({ message: prompt, confirmed: true });
                    }}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white text-[10px] font-medium"
                  >
                    <Wrench size={10} />
                    <span>一键让 AI 修复</span>
                  </button>
                  <button
                    type="button"
                    onClick={clearPrecompileReport}
                    className="text-gray-400 hover:text-white p-0.5"
                  >
                    <X size={12} />
                  </button>
                </div>
              </div>
              <ul className="space-y-0.5 max-h-28 overflow-y-auto">
                {lastPrecompileReport.issues.slice(0, 5).map((iss, idx) => (
                  <li key={`${iss.rule}_${idx}`} style={{ color: 'var(--text-secondary)' }} className="text-[10.5px]">
                    <span className={iss.severity === 'error' ? 'text-rose-400 font-semibold' : 'text-amber-400 font-semibold'}>
                      [{iss.severity === 'error' ? '错误' : '告警'}]
                    </span>{' '}
                    <span className="font-mono">{iss.location}</span>：{iss.message}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Panel>

        {/* 左下角快捷添加主画布逻辑组件（可折叠） */}
        <Panel position="bottom-left">
          {paletteOpen ? (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-secondary)',
              }}
              className="rounded-xl border px-2 py-1.5 shadow-lg flex items-center gap-1 flex-wrap max-w-[560px]"
            >
              <button
                type="button"
                onClick={togglePaletteOpen}
                style={{ color: 'var(--text-muted)' }}
                className="text-[10px] font-semibold px-1 inline-flex items-center gap-1 hover:text-blue-400"
                title="收起逻辑组件栏"
              >
                <Plus size={11} />
                <span>逻辑组件</span>
                <X size={10} className="ml-0.5 opacity-70" />
              </button>
              {MAIN_LOGIC_PALETTE.map((tpl) => (
                <button
                  key={tpl.type}
                  type="button"
                  onClick={() => handleAddLogicNode(tpl)}
                  style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                  className="text-[11px] px-2 py-0.5 rounded-lg border hover:border-blue-500/60 hover:text-blue-400 transition-colors"
                >
                  {tpl.title}
                </button>
              ))}
            </div>
          ) : (
            <button
              type="button"
              onClick={togglePaletteOpen}
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-primary)',
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border text-[11px] font-medium shadow-md hover:border-blue-500/60"
              title="展开主画布逻辑组件栏"
            >
              <Plus size={12} className="text-blue-400" />
              <span>逻辑组件</span>
            </button>
          )}
        </Panel>
      </ReactFlow>

      {/* 逻辑节点属性快编浮窗 */}
      {editingLogicId && (
        <div
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-main)',
            color: 'var(--text-primary)',
          }}
          className="absolute top-14 right-3 w-72 rounded-2xl border p-3.5 shadow-2xl z-20 space-y-2.5 text-xs"
        >
          <div className="flex items-center justify-between">
            <span className="font-bold">编辑逻辑节点 ({editingLogicId})</span>
            <button
              type="button"
              onClick={() => setEditingLogicId(null)}
              className="text-gray-400 hover:text-white"
            >
              <X size={14} />
            </button>
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              节点标题
            </label>
            <input
              value={logicTitle}
              onChange={(e) => setLogicTitle(e.target.value)}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              中文备注
            </label>
            <input
              value={logicNote}
              onChange={(e) => setLogicNote(e.target.value)}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              参数 JSON (params)
            </label>
            <textarea
              value={logicParamsJson}
              onChange={(e) => setLogicParamsJson(e.target.value)}
              rows={5}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-[11px] font-mono"
            />
          </div>
          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={() => handleDeleteLogicNode(editingLogicId)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-rose-400 hover:bg-rose-500/15"
            >
              <Trash2 size={12} />
              <span>删除节点</span>
            </button>
            <button
              type="button"
              onClick={handleApplyLogicEdit}
              className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
            >
              应用修改
            </button>
          </div>
        </div>
      )}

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
