// src/pages/RPAWorkbench/components/FlowCanvas.tsx
import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Panel,
  addEdge,
  SelectionMode,
  useNodesState,
  useEdgesState,
  type Edge,
  type Connection,
  type NodeTypes,
  type OnSelectionChangeParams,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import {
  Copy,
  ClipboardPaste,
  LayoutGrid,
  Save,
  Plus,
  Bug,
  Trash2,
  X,
  AlertTriangle,
  Send,
  ArrowLeft,
  CheckSquare,
  Download,
  Sparkles,
  Undo2,
  RefreshCw,
  ShieldCheck,
  Wrench,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import { rpaApi } from '../../../utils/rpaApi';
import type { RpaFlowEdge, RpaFlowNode as RpaFlowNodeModel, RpaSubflowIr, SliceDebugResult } from '../../../types/rpa';
import RpaFlowNodeComponent, { type RpaCanvasNode } from './RpaFlowNode';

const nodeTypes: NodeTypes = {
  rpaNode: RpaFlowNodeComponent,
};

const QUICK_NODE_PALETTE: Array<{ type: string; title: string; params: Record<string, unknown> }> = [
  { type: 'module_call', title: '调用 Python 模块', params: { module_name: 'demo_task', result_var: 'task_result' } },
  { type: 'if', title: 'IF分支', params: { conditions: [{ value: 'True', mode: 2, name: 'Condition 1' }] } },
  { type: 'log', title: '输出日志', params: { outputs: [{ value: '"日志输出"', mode: 2, name: 'Output' }] } },
  { type: 'wait', title: '等待时间', params: { wait_time: '3' } },
  { type: 'ui_click_placeholder', title: '鼠标点击(待拾取)', params: {} },
  { type: 'ui_gettext_placeholder', title: '获取文本(待拾取)', params: {} },
  { type: 'ui_settext_placeholder', title: '设置文本(待拾取)', params: {} },
  { type: 'cloud_get_var', title: '获取云端变量', params: { var_name: "'PC_Password'", timeout: '5' } },
  { type: 'try', title: 'Try异常捕获', params: {} },
];

function autoLayoutWithDagre(
  nodes: RpaCanvasNode[],
  edges: Edge[]
): RpaCanvasNode[] {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', nodesep: 60, ranksep: 95 });

  for (const n of nodes) {
    const isStart = n.data.irNode.type === 'start';
    g.setNode(n.id, { width: isStart ? 104 : 235, height: isStart ? 44 : 96 });
  }
  for (const e of edges) {
    g.setEdge(e.source, e.target);
  }
  dagre.layout(g);

  return nodes.map((n) => {
    const pos = g.node(n.id);
    const isStart = n.data.irNode.type === 'start';
    return {
      ...n,
      position: {
        x: Math.round((pos?.x || 0) - (isStart ? 52 : 117)),
        y: Math.round((pos?.y || 0) - (isStart ? 22 : 48)),
      },
    };
  });
}

interface SubflowUndoSnapshot {
  nodes: RpaCanvasNode[];
  edges: Edge[];
}

function cloneSubflowSnapshot(curNodes: RpaCanvasNode[], curEdges: Edge[]): SubflowUndoSnapshot {
  return {
    nodes: curNodes.map((n) => ({
      ...n,
      position: { x: n.position.x, y: n.position.y },
      data: {
        ...n.data,
        irNode: {
          ...n.data.irNode,
          params: { ...(n.data.irNode.params || {}) },
          pos: { ...n.data.irNode.pos },
        },
      },
    })),
    edges: curEdges.map((e) => ({
      ...e,
      style: e.style ? { ...e.style } : undefined,
    })),
  };
}

function irToCanvasNodes(
  ir: RpaSubflowIr | undefined,
  warningCountMap: Record<string, number>,
  onRequestDebug: (nodeId: string) => void
): RpaCanvasNode[] {
  const list = ir?.nodes || [];
  return list.map((n, idx) => ({
    id: n.id,
    type: 'rpaNode',
    deletable: n.type !== 'start',
    position: {
      x: Number(n.pos?.x ?? 120 + idx * 240),
      y: Number(n.pos?.y ?? 140),
    },
    data: {
      irNode: n,
      hasWarning: Boolean(warningCountMap[n.id]),
      warningCount: warningCountMap[n.id] || 0,
      onRequestDebug,
    },
  }));
}

function normalizeSubflowHandlePin(
  nodeType: string,
  rawPin: string,
  direction: 'source' | 'target',
  edgeKind: string
): string {
  const pin = String(rawPin || '').trim();
  const low = pin.toLowerCase();
  const nt = String(nodeType || '').trim().toLowerCase();
  const kind = String(edgeKind || 'flow').trim().toLowerCase();

  if (direction === 'target') {
    if (kind === 'data') {
      if (pin.startsWith('EPin_Par') || pin === 'EPC_upass') return pin;
      if (['upass', 'password', 'pwd'].includes(low)) return 'EPC_upass';
      return nt === 'if' ? 'EPin_Par|1' : 'EPin_Par';
    }
    if (!pin || ['flow_in', 'in', 'input', 'default', 'epin_flow_in', 'start', 'entry'].includes(low)) {
      return 'EPin_Flow_In';
    }
    if (!pin.startsWith('EPin_') && !pin.startsWith('EPC_')) {
      return 'EPin_Flow_In';
    }
    return pin;
  }

  if (kind === 'data') {
    if (pin === 'EPin_Ret' || pin === 'EPin_Ret1') return pin;
    return nt === 'var_get' || nt === 'set_val' ? 'EPin_Ret' : 'EPin_Ret1';
  }

  if (nt === 'if') {
    if (pin === 'EPin_Flow_Out' || ['flow_out', 'continue', 'next', 'after', 'epin_flow_out'].includes(low)) {
      return 'EPin_Flow_Out';
    }
    if (
      pin === 'EPin_Sub_Out|1' ||
      ['true', 'yes', 'then', '1', 'cond1', 'condition1', 'epin_sub_out1', 'epin_flow_out1'].includes(low)
    ) {
      return 'EPin_Sub_Out|1';
    }
    if (
      pin === 'EPin_Sub_Out|2' ||
      ['false', 'no', 'else', '2', 'cond2', 'condition2', 'epin_sub_out2', 'epin_flow_out2'].includes(low)
    ) {
      return 'EPin_Sub_Out|2';
    }
    const subM = low.match(/^epin_sub_out\|(\d+)$/);
    if (subM) return `EPin_Sub_Out|${subM[1]}`;
    const numM = low.match(/^(?:cond(?:ition)?_?)?(\d+)$/);
    if (numM) return `EPin_Sub_Out|${numM[1]}`;
    return kind === 'exception' ? 'EPin_Sub_Out|2' : 'EPin_Sub_Out|1';
  }

  if (nt === 'try') {
    if (pin === 'EPin_Flow_Out1' || pin === 'EPin_Flow_Out2' || pin === 'EPin_Flow_Out3') return pin;
    if (['try', 'normal', '1', 'true', 'begin', 'epin_sub_out|1', 'epin_sub_out1', 'epin_flow_out'].includes(low)) {
      return 'EPin_Flow_Out1';
    }
    if (['catch', 'except', 'exception', 'error', 'err', '2', 'false', 'epin_sub_out|2', 'epin_sub_out2'].includes(low)) {
      return 'EPin_Flow_Out2';
    }
    if (['finally', 'end', 'finish', '3', 'epin_sub_out|3', 'epin_sub_out3'].includes(low)) {
      return 'EPin_Flow_Out3';
    }
    return kind === 'exception' ? 'EPin_Flow_Out2' : 'EPin_Flow_Out1';
  }

  if (nt === 'for' || nt === 'while') {
    if (pin === 'EPin_Sub_Out1' || pin === 'EPin_Sub_Out2' || pin === 'EPin_Flow_Out') return pin;
    if (['body', 'loop', '1', 'true', 'epin_sub_out|1', 'epin_flow_out1'].includes(low)) {
      return 'EPin_Sub_Out1';
    }
    if (['done', 'after', 'exit', 'end', '2', 'false', 'epin_sub_out|2', 'epin_flow_out2', 'epin_flow_out', 'flow_out', 'out'].includes(low)) {
      return 'EPin_Sub_Out2';
    }
    return 'EPin_Sub_Out1';
  }

  if (nt === 'sequence') {
    const seqM = low.match(/^epin_flow_out\|(\d+)$/);
    if (seqM) return `EPin_Flow_Out|${seqM[1]}`;
    const altM = low.match(/^(?:seq_?|step_?)?(\d+)$/);
    if (altM) return `EPin_Flow_Out|${altM[1]}`;
    return 'EPin_Flow_Out|1';
  }

  return 'EPin_Flow_Out';
}

function irToCanvasEdges(ir: RpaSubflowIr | undefined): Edge[] {
  const list = ir?.edges || [];
  const nodeTypeMap = new Map<string, string>();
  for (const n of ir?.nodes || []) {
    if (n?.id) nodeTypeMap.set(n.id, n.type || '');
  }
  const seqCounters: Record<string, number> = {};
  return list.map((e, idx) => {
    const isData = e.kind === 'data';
    const srcType = nodeTypeMap.get(e.source) || '';
    const dstType = nodeTypeMap.get(e.target) || '';
    let sourceHandle: string;
    if (srcType === 'sequence' && !/^epin_flow_out\|\d+$/i.test(String(e.source_pin || '').trim())) {
      const nextIdx = (seqCounters[e.source] || 0) + 1;
      seqCounters[e.source] = nextIdx;
      sourceHandle = `EPin_Flow_Out|${nextIdx}`;
    } else {
      sourceHandle = normalizeSubflowHandlePin(srcType, e.source_pin || '', 'source', e.kind || 'flow');
    }
    const targetHandle = normalizeSubflowHandlePin(dstType, e.target_pin || '', 'target', e.kind || 'flow');
    return {
      id: `e_${e.source}_${sourceHandle}_${e.target}_${targetHandle}_${idx}`,
      source: e.source,
      sourceHandle,
      target: e.target,
      targetHandle,
      animated: isData,
      label: sourceHandle.startsWith('EPin_Sub_Out|1')
        ? '真'
        : sourceHandle.startsWith('EPin_Sub_Out|2')
          ? '假'
          : sourceHandle === 'EPin_Flow_Out1'
            ? '正常'
            : sourceHandle === 'EPin_Flow_Out2'
              ? '异常'
              : sourceHandle === 'EPin_Flow_Out3'
                ? '结束'
                : isData
                  ? '数据'
                  : undefined,
      style: {
        stroke: isData ? '#22c55e' : '#60a5fa',
        strokeWidth: 1.8,
      },
    };
  });
}

export default function FlowCanvas() {
  const {
    detail,
    activeSubflowId,
    selectedNodeIds,
    canvasRenderNonce,
    decompileWarnings,
    lastDecompileStats,
    isPrecompiling,
    lastPrecompileReport,
    setSelectedNodeIds,
    enterMainCanvas,
    saveSubflowIr,
    refreshCanvasFromServer,
    runPrecompileCheck,
    clearPrecompileReport,
    compileSelectionToClipboard,
    decompileAndApplyFlowCopy,
    exportCurrentProjectBundle,
    triggerAiModifySelection,
    updateProjectMeta,
    sendChat,
    fetchKbAssets,
    showToast,
  } = useRpaStore();

  const [paletteOpen, setPaletteOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem('rpa_subflow_palette_open') !== '0';
    } catch {
      return true;
    }
  });
  const togglePaletteOpen = () => {
    setPaletteOpen((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('rpa_subflow_palette_open', next ? '1' : '0');
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const activeSubflow = useMemo(
    () => detail?.subflows.find((s) => s.id === activeSubflowId),
    [detail, activeSubflowId]
  );

  const warningCountMap = useMemo(() => {
    const map: Record<string, number> = {};
    for (const w of decompileWarnings) {
      if (w.node_id) {
        map[w.node_id] = (map[w.node_id] || 0) + 1;
      }
    }
    return map;
  }, [decompileWarnings]);

  const [nodes, setNodes, onNodesChange] = useNodesState<RpaCanvasNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedEdgeIds, setSelectedEdgeIds] = useState<string[]>([]);
  const [dirtyForIr, setDirtyForIr] = useState<RpaSubflowIr | undefined>(undefined);
  const dirty = Boolean(activeSubflow?.flow_ir && dirtyForIr === activeSubflow.flow_ir);

  // 节点属性快速编辑栏（按子流程绑定，切换子流程自动失效）
  const [editingTarget, setEditingTarget] = useState<{ subflowId: string; nodeId: string } | null>(null);
  const editingNodeId =
    editingTarget && editingTarget.subflowId === activeSubflowId ? editingTarget.nodeId : null;
  const [editTitle, setEditTitle] = useState('');
  const [editNote, setEditNote] = useState('');
  const [editParamsJson, setEditParamsJson] = useState('');

  // 粘贴艺赛旗 JSON 弹窗
  const [pasteModalOpen, setPasteModalOpen] = useState(false);
  const [pasteJsonText, setPasteJsonText] = useState('');

  // 故障切片排错弹窗
  const [debugTargetNodeId, setDebugTargetNodeId] = useState<string | null>(null);
  const [debugTraceback, setDebugTraceback] = useState('');
  const [isSlicing, setIsSlicing] = useState(false);
  const [slicePreview, setSlicePreview] = useState<SliceDebugResult | null>(null);
  const [l4RecordOpen, setL4RecordOpen] = useState(false);
  const [l4Title, setL4Title] = useState('');
  const [l4Pattern, setL4Pattern] = useState('');
  const [l4RootCause, setL4RootCause] = useState('');
  const [l4FixSolution, setL4FixSolution] = useState('');
  const [isSavingL4, setIsSavingL4] = useState(false);

  // 右键菜单
  const [contextMenu, setContextMenu] = useState<{
    nodeId: string;
    x: number;
    y: number;
  } | null>(null);

  const openDebugModal = useCallback((nodeId: string) => {
    setDebugTargetNodeId(nodeId);
    setDebugTraceback('');
    setSlicePreview(null);
    setL4RecordOpen(false);
    setContextMenu(null);
  }, []);

  const undoScopeKey = `${detail?.project.id || ''}:${activeSubflowId}`;
  const historyRef = useRef<SubflowUndoSnapshot[]>([]);
  const historyScopeRef = useRef<string>('');
  const [undoState, setUndoState] = useState<{ scopeKey: string; count: number }>({
    scopeKey: '',
    count: 0,
  });
  const undoCount = undoState.scopeKey === undoScopeKey ? undoState.count : 0;

  const pushUndoSnapshot = useCallback(
    (curNodes: RpaCanvasNode[], curEdges: Edge[]) => {
      if (historyScopeRef.current !== undoScopeKey) {
        historyRef.current = [];
        historyScopeRef.current = undoScopeKey;
      }
      const stack = historyRef.current;
      stack.push(cloneSubflowSnapshot(curNodes, curEdges));
      if (stack.length > 50) {
        stack.shift();
      }
      setUndoState({ scopeKey: undoScopeKey, count: stack.length });
    },
    [undoScopeKey]
  );

  const handleUndo = useCallback(() => {
    if (historyScopeRef.current !== undoScopeKey || historyRef.current.length === 0) {
      return;
    }
    const snap = historyRef.current.pop();
    if (!snap) return;
    setUndoState({ scopeKey: undoScopeKey, count: historyRef.current.length });
    setNodes(snap.nodes);
    setEdges(snap.edges);
    setEditingTarget(null);
    setContextMenu(null);
    setDirtyForIr(activeSubflow?.flow_ir);
    showToast(
      'ok',
      historyRef.current.length > 0
        ? `已撤销上一步操作（还可撤销 ${historyRef.current.length} 步）`
        : '已撤销上一步操作'
    );
  }, [undoScopeKey, setNodes, setEdges, activeSubflow?.flow_ir, showToast]);

  const undoRef = useRef(handleUndo);
  useEffect(() => {
    undoRef.current = handleUndo;
  }, [handleUndo]);

  const modalOpenRef = useRef(false);
  useEffect(() => {
    modalOpenRef.current = Boolean(pasteModalOpen || debugTargetNodeId);
  }, [pasteModalOpen, debugTargetNodeId]);

  useEffect(() => {
    const onWindowKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z') {
        return;
      }
      if (modalOpenRef.current) return;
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

  // 子流程切换、服务端 IR 更新或刷新画布时清空并重新渲染
  useEffect(() => {
    setNodes(irToCanvasNodes(activeSubflow?.flow_ir, warningCountMap, openDebugModal));
    setEdges(irToCanvasEdges(activeSubflow?.flow_ir));
  }, [activeSubflow?.id, activeSubflow?.flow_ir, canvasRenderNonce, warningCountMap, openDebugModal, setNodes, setEdges]);

  const buildCurrentIr = useCallback((): RpaSubflowIr => {
    const irNodes: RpaFlowNodeModel[] = nodes.map((n) => ({
      ...n.data.irNode,
      pos: {
        x: Math.round(n.position.x),
        y: Math.round(n.position.y),
      },
    }));
    const irEdges: RpaFlowEdge[] = edges.map((e) => {
      const srcPin = e.sourceHandle || 'EPin_Flow_Out';
      const dstPin = e.targetHandle || 'EPin_Flow_In';
      const isData =
        srcPin.startsWith('EPin_Ret') ||
        dstPin.startsWith('EPin_Par') ||
        dstPin.startsWith('EPC_');
      return {
        source: e.source,
        source_pin: srcPin,
        target: e.target,
        target_pin: dstPin,
        kind: isData ? 'data' : 'flow',
      };
    });
    return {
      subflow_id: activeSubflow?.flow_ir?.subflow_id || activeSubflow?.id || 'sf_02',
      name: activeSubflow?.name || '子流程',
      nodes: irNodes,
      edges: irEdges,
    };
  }, [nodes, edges, activeSubflow]);

  const handleSaveCanvas = async () => {
    if (!activeSubflow) return;
    await saveSubflowIr(activeSubflow.id, buildCurrentIr());
    setDirtyForIr(undefined);
  };

  const handleAutoLayout = () => {
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => autoLayoutWithDagre(prev, edges));
    setDirtyForIr(activeSubflow?.flow_ir);
  };

  const handleConnect = useCallback(
    (connection: Connection) => {
      pushUndoSnapshot(nodes, edges);
      setEdges((eds) =>
        addEdge(
          {
            ...connection,
            style: { stroke: '#60a5fa', strokeWidth: 1.8 },
          },
          eds
        )
      );
      setDirtyForIr(activeSubflow?.flow_ir);
    },
    [nodes, edges, pushUndoSnapshot, setEdges, activeSubflow?.flow_ir]
  );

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
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => prev.filter((n) => !delNodeSet.has(n.id)));
    setEdges((prev) =>
      prev.filter(
        (e) => !delEdgeSet.has(e.id) && !delNodeSet.has(e.source) && !delNodeSet.has(e.target)
      )
    );
    if (editingNodeId && delNodeSet.has(editingNodeId)) setEditingTarget(null);
    setContextMenu(null);
    setSelectedNodeIds([]);
    setSelectedEdgeIds([]);
    setDirtyForIr(activeSubflow?.flow_ir);
  }, [
    selectedNodeIds,
    selectedEdgeIds,
    nodes,
    edges,
    pushUndoSnapshot,
    setNodes,
    setEdges,
    editingNodeId,
    setSelectedNodeIds,
    activeSubflow?.flow_ir,
    showToast,
  ]);

  const handleAddQuickNode = (tpl: { type: string; title: string; params: Record<string, unknown> }) => {
    const nextNum = nodes.length + 1;
    let candidateId = `n${nextNum}`;
    const existingIds = new Set(nodes.map((n) => n.id));
    let k = nextNum;
    while (existingIds.has(candidateId)) {
      k += 1;
      candidateId = `n${k}`;
    }

    const posX = 160 + (nodes.length % 5) * 240;
    const posY = 140 + Math.floor(nodes.length / 5) * 140;
    const irNode: RpaFlowNodeModel = {
      id: candidateId,
      type: tpl.type,
      title: tpl.title,
      note: '',
      params: tpl.params,
      pos: { x: posX, y: posY },
    };

    const newNode: RpaCanvasNode = {
      id: candidateId,
      type: 'rpaNode',
      position: { x: posX, y: posY },
      data: {
        irNode,
        hasWarning: false,
        warningCount: 0,
        onRequestDebug: openDebugModal,
      },
    };
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => [...prev, newNode]);
    setDirtyForIr(activeSubflow?.flow_ir);
  };

  const handleSelectAll = useCallback(() => {
    setNodes((prev) => prev.map((n) => ({ ...n, selected: true })));
    setSelectedNodeIds(nodes.map((n) => n.id));
  }, [nodes, setNodes, setSelectedNodeIds]);

  const handleOpenNodeEdit = (node: RpaCanvasNode) => {
    if (node.data.irNode.type === 'start') {
      setEditingTarget(null);
      return;
    }
    setEditingTarget({ subflowId: activeSubflowId, nodeId: node.id });
    setEditTitle(node.data.irNode.title || '');
    setEditNote(node.data.irNode.note || '');
    setEditParamsJson(JSON.stringify(node.data.irNode.params || {}, null, 2));
  };

  const handleApplyNodeEdit = () => {
    if (!editingNodeId) return;
    let parsedParams: Record<string, unknown> = {};
    try {
      const obj = JSON.parse(editParamsJson || '{}');
      if (obj && typeof obj === 'object') parsedParams = obj as Record<string, unknown>;
    } catch {
      showToast('err', '节点 params JSON 格式不合法');
      return;
    }

    pushUndoSnapshot(nodes, edges);
    setNodes((prev) =>
      prev.map((n) => {
        if (n.id !== editingNodeId) return n;
        const updatedIr: RpaFlowNodeModel = {
          ...n.data.irNode,
          title: editTitle.trim() || n.data.irNode.title,
          note: editNote,
          params: parsedParams,
        };
        return {
          ...n,
          data: {
            ...n.data,
            irNode: updatedIr,
          },
        };
      })
    );
    setDirtyForIr(activeSubflow?.flow_ir);
    setEditingTarget(null);
  };

  const handleDeleteNode = (nodeId: string) => {
    const targetNode = nodes.find((n) => n.id === nodeId);
    if (nodeId === 'start' || targetNode?.data.irNode.type === 'start') {
      showToast('err', '「开始」节点为流程起点，不可删除');
      setContextMenu(null);
      return;
    }
    pushUndoSnapshot(nodes, edges);
    setNodes((prev) => prev.filter((n) => n.id !== nodeId));
    setEdges((prev) => prev.filter((e) => e.source !== nodeId && e.target !== nodeId));
    setDirtyForIr(activeSubflow?.flow_ir);
    if (editingNodeId === nodeId) setEditingTarget(null);
    setContextMenu(null);
  };

  const handlePasteFlowCopyText = useCallback(
    async (rawText: string) => {
      const trimmed = rawText.trim();
      if (!trimmed) return false;
      try {
        const parsed = JSON.parse(trimmed) as Record<string, unknown>;
        const dataObj = parsed?.data as Record<string, unknown> | undefined;
        const isFlowCopy =
          parsed?.type === 'flow_copy' ||
          Array.isArray(parsed?.NodeList) ||
          Array.isArray(dataObj?.NodeList);
        if (!isFlowCopy) return false;
        const res = await decompileAndApplyFlowCopy(parsed);
        if (res) {
          setPasteModalOpen(false);
          setPasteJsonText('');
          return true;
        }
      } catch {
        // ignore non-flow_copy clipboard text
      }
      return false;
    },
    [decompileAndApplyFlowCopy]
  );

  // 支持在画布聚焦时 Ctrl+V 直接逆向反编译艺赛旗 flow_copy JSON
  const handleCanvasPaste = async (e: React.ClipboardEvent<HTMLDivElement>) => {
    const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
    if (tag === 'input' || tag === 'textarea') return;
    const text = e.clipboardData?.getData('text/plain') || '';
    if (!text) return;
    const ok = await handlePasteFlowCopyText(text);
    if (ok) {
      e.preventDefault();
    }
  };

  const handleGenerateSlice = async () => {
    if (!detail || !debugTargetNodeId) return;
    setIsSlicing(true);
    try {
      const currentIr = buildCurrentIr();
      const res = await rpaApi.sliceDebug({
        flow_ir: currentIr as unknown as Record<string, unknown>,
        error_node_id: debugTargetNodeId,
        error_traceback: debugTraceback.trim(),
        python_modules: detail.modules.map((m) => ({
          filename: m.filename,
          summary: m.summary,
          code: m.code,
        })),
        configs: detail.configs.map((c) => ({
          kind: c.kind,
          section: c.section,
          key: c.key_name,
          default: c.default_value,
          desc: c.description,
        })),
      });
      setSlicePreview(res);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '故障切片生成失败');
    } finally {
      setIsSlicing(false);
    }
  };

  const handleSendSliceToChat = async () => {
    if (!slicePreview) return;
    const prompt = slicePreview.diagnostic_prompt;
    setDebugTargetNodeId(null);
    setSlicePreview(null);
    await updateProjectMeta({ stage: 'debugging' });
    await sendChat({ message: prompt, confirmed: false });
  };

  return (
    <div
      tabIndex={0}
      onPaste={(e) => void handleCanvasPaste(e)}
      onClick={() => setContextMenu(null)}
      onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
          const tag = (e.target as HTMLElement | null)?.tagName;
          if (tag !== 'INPUT' && tag !== 'TEXTAREA') {
            e.preventDefault();
            handleSelectAll();
          }
        }
      }}
      style={{ backgroundColor: 'var(--bg-base)' }}
      className="flex-1 h-full relative focus:outline-none overflow-hidden"
    >
      <ReactFlow
        key={`sf_${activeSubflowId || 'none'}_${canvasRenderNonce}`}
        style={{ backgroundColor: 'var(--bg-base)' }}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        panOnDrag={[2]}
        selectionOnDrag
        selectionMode={SelectionMode.Partial}
        onPaneContextMenu={(e) => e.preventDefault()}
        onNodeDragStart={() => pushUndoSnapshot(nodes, edges)}
        onNodesChange={(changes) => {
          const removeChanges = changes.getByType('remove');
          if (removeChanges.length > 0) {
            const hasStart = removeChanges.some((c) => {
              const found = nodes.find((n) => n.id === c.id);
              return c.id === 'start' || found?.data.irNode.type === 'start';
            });
            if (hasStart) {
              showToast('err', '「开始」节点为流程起点，不可删除');
              return;
            }
            pushUndoSnapshot(nodes, edges);
          }
          onNodesChange(changes);
          if (changes.getByType('position').length > 0 || removeChanges.length > 0) {
            setDirtyForIr(activeSubflow?.flow_ir);
          }
        }}
        onEdgesChange={(changes) => {
          if (changes.getByType('remove').length > 0) {
            pushUndoSnapshot(nodes, edges);
            setDirtyForIr(activeSubflow?.flow_ir);
          }
          onEdgesChange(changes);
        }}
        onConnect={handleConnect}
        onSelectionChange={handleSelectionChange}
        onNodeClick={(_, node) => handleOpenNodeEdit(node)}
        onNodeContextMenu={(e, node) => {
          e.preventDefault();
          setContextMenu({ nodeId: node.id, x: e.clientX, y: e.clientY });
        }}
        fitView
        deleteKeyCode={['Delete', 'Backspace']}
      >
        <Background bgColor="var(--bg-base)" color="var(--border-main)" gap={18} size={1} />
        <Controls />
        <MiniMap
          pannable
          zoomable
          style={{ backgroundColor: 'var(--bg-panel)' }}
          nodeColor={() => '#3b82f6'}
        />

        {/* 顶部工具浮条 */}
        <Panel position="top-left" className="flex flex-col items-start gap-1.5 max-w-[92%]">
          <div className="flex flex-wrap items-center gap-1.5">
            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={enterMainCanvas}
                aria-label="返回 Main 主画布"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
              >
                <ArrowLeft size={13} />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                返回 Main 主画布
              </div>
            </div>

            <button
              type="button"
              onClick={() => void compileSelectionToClipboard(false)}
              disabled={nodes.length === 0}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium shadow-sm"
              title="将选中节点（未选中时为当前子流程全量）编译为艺赛旗 flow_copy JSON 并写入剪贴板"
            >
              <Copy size={12} />
              <span>
                {selectedNodeIds.length > 0
                  ? `复制选中(${selectedNodeIds.length})`
                  : '复制组件'}
              </span>
            </button>

            {selectedNodeIds.some((id) => id !== 'start') && (
              <button
                type="button"
                onClick={triggerAiModifySelection}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-medium shadow-sm"
                title="将框选的画布节点及关联 Python 模块设为定向修改目标交由 AI 改造"
              >
                <Sparkles size={12} />
                <span>
                  AI 修改({selectedNodeIds.filter((id) => id !== 'start').length})
                </span>
              </button>
            )}

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={() => setPasteModalOpen(true)}
                aria-label="粘贴艺赛旗组件"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
              >
                <ClipboardPaste size={13} className="text-emerald-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                粘贴艺赛旗组件 (Ctrl+V)
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleSelectAll}
                disabled={nodes.length === 0}
                aria-label="全选"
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
                刷新并重绘当前画布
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
                撤销上一步画布操作 (Ctrl+Z)
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={handleDeleteSelected}
                disabled={
                  selectedNodeIds.filter((id) => id !== 'start').length === 0 &&
                  selectedEdgeIds.length === 0
                }
                aria-label="删除选中"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-35 hover:text-rose-400"
              >
                <Trash2 size={13} className="text-rose-400" />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                删除选中节点/连线
              </div>
            </div>

            <div className="relative group/sw inline-flex items-center">
              <button
                type="button"
                onClick={() => void exportCurrentProjectBundle()}
                aria-label="导出工程"
                className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
              >
                <Download size={13} />
              </button>
              <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
                导出完整工程 (.json)
              </div>
            </div>

            <button
              type="button"
              onClick={() => void handleSaveCanvas()}
              disabled={!dirty || !activeSubflow}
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
                dirty
                  ? 'bg-emerald-600 hover:bg-emerald-500 text-white'
                  : 'border cursor-default'
              }`}
            >
              <Save size={12} />
              <span>{dirty ? '保存*' : '已同步'}</span>
            </button>

            {lastDecompileStats && (
              <span
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-muted)',
                }}
                className="text-[10.5px] px-2 py-1 rounded-lg border"
              >
                压缩 {lastDecompileStats.compression_ratio}%
              </span>
            )}

            {decompileWarnings.length > 0 && (
              <span className="inline-flex items-center gap-1 text-[10.5px] px-2 py-1 rounded-lg bg-rose-500/15 border border-rose-500/35 text-rose-400">
                <AlertTriangle size={11} />
                <span>硬编码 {decompileWarnings.length}</span>
              </span>
            )}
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

          {activeSubflow && (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--text-secondary)',
              }}
              className="flex flex-wrap items-center gap-2 px-2.5 py-1 rounded-xl border text-[10.5px] shadow-sm"
            >
              <span className="font-semibold text-blue-400">{activeSubflow.name}</span>
              {activeSubflow.description && (
                <span style={{ color: 'var(--text-muted)' }} className="truncate max-w-[260px]" title={activeSubflow.description}>
                  · {activeSubflow.description}
                </span>
              )}
              {(activeSubflow.inputs?.length || 0) > 0 && (
                <span className="px-1.5 py-0.2 rounded bg-cyan-500/15 text-cyan-400 font-mono text-[10px]">
                  IN: {activeSubflow.inputs?.map((p) => p.name).join(', ')}
                </span>
              )}
              {(activeSubflow.outputs?.length || 0) > 0 && (
                <span className="px-1.5 py-0.2 rounded bg-emerald-500/15 text-emerald-400 font-mono text-[10px]">
                  OUT: {activeSubflow.outputs?.map((p) => p.name).join(', ')}
                </span>
              )}
            </div>
          )}
        </Panel>

        {/* 左下角快捷添加节点面板（可折叠） */}
        <Panel position="bottom-left">
          {paletteOpen ? (
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-secondary)',
              }}
              className="rounded-xl border px-2 py-1.5 shadow-lg flex items-center gap-1 flex-wrap max-w-[540px]"
            >
              <button
                type="button"
                onClick={togglePaletteOpen}
                style={{ color: 'var(--text-muted)' }}
                className="text-[10px] font-semibold px-1 inline-flex items-center gap-1 hover:text-blue-400"
                title="收起组件栏"
              >
                <Plus size={11} />
                <span>加节点</span>
                <X size={10} className="ml-0.5 opacity-70" />
              </button>
              {QUICK_NODE_PALETTE.map((tpl) => (
                <button
                  key={tpl.type}
                  type="button"
                  onClick={() => handleAddQuickNode(tpl)}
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
              title="展开快捷节点栏"
            >
              <Plus size={12} className="text-blue-400" />
              <span>加节点</span>
            </button>
          )}
        </Panel>
      </ReactFlow>

      {/* 节点属性快编抽屉 */}
      {editingNodeId && (
        <div
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-main)',
            color: 'var(--text-primary)',
          }}
          className="absolute top-14 right-3 w-72 rounded-2xl border p-3.5 shadow-2xl z-20 space-y-2.5 text-xs"
        >
          <div className="flex items-center justify-between">
            <span className="font-bold">编辑节点 ({editingNodeId})</span>
            <button
              type="button"
              onClick={() => setEditingTarget(null)}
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
              value={editTitle}
              onChange={(e) => setEditTitle(e.target.value)}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs focus:outline-none focus:border-blue-500"
            />
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              中文备注
            </label>
            <input
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-xs focus:outline-none focus:border-blue-500"
            />
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              参数 JSON (params)
            </label>
            <textarea
              value={editParamsJson}
              onChange={(e) => setEditParamsJson(e.target.value)}
              rows={6}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5 text-[11px] font-mono focus:outline-none focus:border-blue-500"
            />
          </div>
          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={() => openDebugModal(editingNodeId)}
              className="inline-flex items-center gap-1 text-[11px] text-rose-400 hover:underline"
            >
              <Bug size={12} />
              <span>切片排错</span>
            </button>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => handleDeleteNode(editingNodeId)}
                className="p-1.5 rounded-lg text-rose-400 hover:bg-rose-500/15"
                title="删除节点"
              >
                <Trash2 size={13} />
              </button>
              <button
                type="button"
                onClick={handleApplyNodeEdit}
                className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
              >
                应用修改
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 右键节点上下文菜单 */}
      {contextMenu && (
        <div
          style={{
            top: Math.min(contextMenu.y, window.innerHeight - 120),
            left: Math.min(contextMenu.x, window.innerWidth - 200),
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'var(--border-main)',
            color: 'var(--text-primary)',
          }}
          className="fixed z-50 w-44 rounded-xl border shadow-2xl p-1.5 text-xs"
          onClick={(e) => e.stopPropagation()}
        >
          {nodes.find((n) => n.id === contextMenu.nodeId)?.data.irNode.type === 'start' ? (
            <div style={{ color: 'var(--text-muted)' }} className="px-2.5 py-1.5 text-[11px]">
              「开始」为固定起点，不可删除
            </div>
          ) : (
            <>
              <button
                type="button"
                onClick={() => openDebugModal(contextMenu.nodeId)}
                className="w-full px-2.5 py-1.5 rounded-lg flex items-center gap-2 hover:bg-rose-500/15 text-rose-400 text-left"
              >
                <Bug size={13} />
                <span>发起故障切片排错</span>
              </button>
              <button
                type="button"
                onClick={() => handleDeleteNode(contextMenu.nodeId)}
                className="w-full px-2.5 py-1.5 rounded-lg flex items-center gap-2 hover:bg-gray-700/40 text-left"
              >
                <Trash2 size={13} />
                <span>删除此节点</span>
              </button>
            </>
          )}
        </div>
      )}

      {/* 粘贴艺赛旗 JSON 弹窗 */}
      {pasteModalOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-xl rounded-2xl border p-5 shadow-2xl space-y-3"
          >
            <div className="flex items-center justify-between">
              <div className="font-bold text-sm flex items-center gap-2">
                <ClipboardPaste size={16} className="text-emerald-400" />
                <span>粘贴艺赛旗 flow_copy JSON（反编译瘦身）</span>
              </div>
              <button
                type="button"
                onClick={() => setPasteModalOpen(false)}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>
            <p style={{ color: 'var(--text-muted)' }} className="text-xs">
              在艺赛旗设计器中框选节点 Ctrl+C 后粘贴到此处（也可直接点击画布空白处按 Ctrl+V），系统将自动解码 Base64 并执行硬编码扫描。
            </p>
            <textarea
              value={pasteJsonText}
              onChange={(e) => setPasteJsonText(e.target.value)}
              rows={9}
              placeholder='{"data":{"LineList":[...],"NodeList":[...]},"type":"flow_copy"}'
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-xl border p-3 text-xs font-mono focus:outline-none focus:border-blue-500"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPasteModalOpen(false)}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400 hover:bg-gray-700/40"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => {
                  void handlePasteFlowCopyText(pasteJsonText).then((ok) => {
                    if (!ok) showToast('err', '未能识别合法的艺赛旗 flow_copy JSON');
                  });
                }}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
              >
                反编译并还原画布
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 故障局部切片排错弹窗 */}
      {debugTargetNodeId && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-2xl max-h-[85vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
          >
            <div className="flex items-center justify-between">
              <div className="font-bold text-sm flex items-center gap-2 text-rose-400">
                <Bug size={17} />
                <span>故障局部切片排错（目标节点: {debugTargetNodeId}）</span>
              </div>
              <button
                type="button"
                onClick={() => setDebugTargetNodeId(null)}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <div>
              <label style={{ color: 'var(--text-muted)' }} className="block text-xs mb-1">
                粘贴艺赛旗控制台报错堆栈或日志（将自动切取上游 2 跳 + 下游 1 跳 + 关联模块与参数）
              </label>
              <textarea
                value={debugTraceback}
                onChange={(e) => setDebugTraceback(e.target.value)}
                rows={4}
                placeholder="例如: RuntimeError: Access database locked / 元素拾取超时..."
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-xl border p-2.5 text-xs font-mono focus:outline-none focus:border-blue-500"
              />
            </div>

            {!slicePreview ? (
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setDebugTargetNodeId(null)}
                  className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={isSlicing}
                  onClick={() => void handleGenerateSlice()}
                  className="px-4 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-medium"
                >
                  {isSlicing ? '正在切片压缩...' : '生成精简诊断切片包'}
                </button>
              </div>
            ) : (
              <div className="flex-1 overflow-y-auto space-y-2.5">
                <div className="flex items-center justify-between gap-2 text-xs text-emerald-400">
                  <span>
                    切片完成：{slicePreview.sliced_nodes.length} 个相关节点 /{' '}
                    {slicePreview.related_modules.length} 个模块 / 估算{' '}
                    {slicePreview.estimated_tokens} Tokens
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setL4Title(`${debugTargetNodeId} 异常排错经验`);
                      setL4Pattern(debugTraceback.trim().split('\n')[0] || '');
                      setL4RootCause('');
                      setL4FixSolution('');
                      setL4RecordOpen((v) => !v);
                    }}
                    className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-400 hover:bg-amber-500/30 text-[11px]"
                  >
                    记录为 L4 排错经验
                  </button>
                </div>

                {slicePreview.matched_kb_cases && slicePreview.matched_kb_cases.length > 0 && (
                  <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-2.5 space-y-1.5 text-xs">
                    <div className="font-semibold text-amber-400">
                      命中历史 L4 排错经验库（{slicePreview.matched_kb_cases.length} 条）
                    </div>
                    {slicePreview.matched_kb_cases.map((mc) => (
                      <div key={mc.id} className="text-[11px] space-y-0.5">
                        <div className="font-medium text-amber-300">
                          {mc.name} (v{mc.current_version})
                        </div>
                        <div style={{ color: 'var(--text-secondary)' }}>
                          根因：{mc.root_cause} | 解法：{mc.fix_solution}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {l4RecordOpen && (
                  <div
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="rounded-xl border p-2.5 space-y-2 text-xs"
                  >
                    <div className="font-semibold text-amber-400">归档本次故障修复为 L4 经验资产</div>
                    <input
                      value={l4Title}
                      onChange={(e) => setL4Title(e.target.value)}
                      placeholder="经验名称"
                      style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1"
                    />
                    <input
                      value={l4Pattern}
                      onChange={(e) => setL4Pattern(e.target.value)}
                      placeholder="报错特征/关键字或正则"
                      style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1 font-mono text-[11px]"
                    />
                    <input
                      value={l4RootCause}
                      onChange={(e) => setL4RootCause(e.target.value)}
                      placeholder="根因分析"
                      style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1"
                    />
                    <textarea
                      value={l4FixSolution}
                      onChange={(e) => setL4FixSolution(e.target.value)}
                      rows={2}
                      placeholder="标准修复方案..."
                      style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1"
                    />
                    <div className="flex justify-end">
                      <button
                        type="button"
                        disabled={isSavingL4}
                        onClick={() => {
                          if (!l4Title.trim() || !l4Pattern.trim() || !l4FixSolution.trim()) {
                            showToast('err', '请填写经验名称、报错特征与修复方案');
                            return;
                          }
                          setIsSavingL4(true);
                          void rpaApi
                            .createKbAsset({
                              layer: 'L4',
                              name: l4Title.trim(),
                              summary: l4RootCause.trim() || l4Title.trim(),
                              tags: ['L4', '联调排错'],
                              content: {
                                error_pattern: l4Pattern.trim(),
                                root_cause: l4RootCause.trim(),
                                fix_solution: l4FixSolution.trim(),
                              },
                              user_confirmed: true,
                              changelog: '故障切片排错闭环归档',
                            })
                            .then(() => {
                              setL4RecordOpen(false);
                              void fetchKbAssets();
                              showToast('ok', '已记录为 verified L4 排错经验');
                            })
                            .catch((err) => {
                              showToast('err', err instanceof Error ? err.message : '保存失败');
                            })
                            .finally(() => setIsSavingL4(false));
                        }}
                        className="px-3 py-1 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-[11px] font-medium"
                      >
                        {isSavingL4 ? '保存中...' : '确认入库 L4'}
                      </button>
                    </div>
                  </div>
                )}

                <pre
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-secondary)',
                  }}
                  className="rounded-xl border p-3 text-[11px] font-mono whitespace-pre-wrap max-h-60 overflow-y-auto"
                >
                  {slicePreview.diagnostic_prompt}
                </pre>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setSlicePreview(null)}
                    className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
                  >
                    重新切片
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSendSliceToChat()}
                    className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
                  >
                    <Send size={13} />
                    <span>一键发送至左侧 AI 诊断排错</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
