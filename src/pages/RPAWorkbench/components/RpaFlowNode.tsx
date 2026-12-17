// src/pages/RPAWorkbench/components/RpaFlowNode.tsx
import { memo } from 'react';
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react';
import {
  Code2,
  GitBranch,
  Repeat,
  ShieldAlert,
  Clock,
  Terminal,
  Cloud,
  MousePointerClick,
  Lock,
  Variable,
  Workflow,
  AlertTriangle,
  Crosshair,
  Bug,
  Play,
} from 'lucide-react';
import type { RpaFlowNode as RpaFlowNodeModel } from '../../../types/rpa';

export interface RpaCanvasNodeData extends Record<string, unknown> {
  irNode: RpaFlowNodeModel;
  hasWarning: boolean;
  warningCount: number;
  onRequestDebug: (nodeId: string) => void;
}

export type RpaCanvasNode = Node<RpaCanvasNodeData, 'rpaNode'>;

function resolveNodeVisual(irType: string) {
  switch (irType) {
    case 'code':
    case 'module_call':
      return { icon: Code2, accentCls: 'text-blue-400', badge: irType === 'module_call' ? '模块' : '代码' };
    case 'if':
      return { icon: GitBranch, accentCls: 'text-amber-400', badge: '分支' };
    case 'for':
    case 'while':
    case 'sequence':
      return { icon: Repeat, accentCls: 'text-purple-400', badge: irType.toUpperCase() };
    case 'try':
    case 'raise':
      return { icon: ShieldAlert, accentCls: 'text-rose-400', badge: irType === 'try' ? '异常' : '抛出' };
    case 'wait':
      return { icon: Clock, accentCls: 'text-cyan-400', badge: '等待' };
    case 'log':
      return { icon: Terminal, accentCls: 'text-emerald-400', badge: '日志' };
    case 'cloud_download_file':
      return { icon: Cloud, accentCls: 'text-sky-400', badge: '下载文件' };
    case 'cloud_get_var':
      return { icon: Cloud, accentCls: 'text-sky-400', badge: '云变量' };
    case 'get_screen_lock':
    case 'unlock_screen':
      return { icon: Lock, accentCls: 'text-orange-400', badge: '锁屏' };
    case 'ui_click_placeholder':
    case 'ui_gettext_placeholder':
    case 'ui_settext_placeholder':
    case 'uia_click':
    case 'uia_gettext':
    case 'driver_input':
    case 'keyboard':
      return { icon: MousePointerClick, accentCls: 'text-indigo-400', badge: 'UI/输入' };
    case 'var_get':
    case 'var_set':
    case 'set_val':
      return { icon: Variable, accentCls: 'text-teal-400', badge: '变量' };
    default:
      return { icon: Workflow, accentCls: 'text-gray-400', badge: irType };
  }
}

function RpaFlowNodeComponent({ data, selected }: NodeProps<RpaCanvasNode>) {
  const { irNode, hasWarning, warningCount, onRequestDebug } = data;

  if (irNode.type === 'start') {
    return (
      <div
        className={`relative rounded-full border-2 px-4 py-2 min-w-[96px] flex items-center justify-center gap-1.5 shadow-md transition-all select-none ${
          selected
            ? 'border-emerald-400 ring-2 ring-emerald-500/35'
            : 'border-emerald-500/60 hover:border-emerald-400'
        }`}
        style={{
          backgroundColor: 'rgba(16, 185, 129, 0.14)',
          color: 'var(--text-primary)',
        }}
        title="子流程起点（与艺赛旗设计器「开始」组件对应）"
      >
        <Play size={13} className="fill-emerald-400 text-emerald-400 shrink-0" />
        <span className="text-xs font-bold tracking-wide">
          {irNode.title || '开始'}
        </span>
        <Handle
          id="EPin_Flow_Out"
          type="source"
          position={Position.Right}
          style={{ width: 9, height: 9, background: '#10b981', border: '2px solid #064e3b' }}
        />
      </div>
    );
  }

  const visual = resolveNodeVisual(irNode.type);
  const Icon = visual.icon;

  const isPlaceholder =
    Boolean(irNode.needs_pickup) ||
    irNode.type === 'ui_click_placeholder' ||
    irNode.type === 'ui_gettext_placeholder' ||
    irNode.type === 'ui_settext_placeholder';

  const isIf = irNode.type === 'if';
  const isTry = irNode.type === 'try';
  const isSequence = irNode.type === 'sequence';
  const isForOrWhile = irNode.type === 'for' || irNode.type === 'while';
  const isVarGetOnly = irNode.type === 'var_get';
  const isVarSetOnly = irNode.type === 'var_set';
  const hasDataOut =
    irNode.type === 'cloud_download_file' ||
    irNode.type === 'cloud_get_var' ||
    irNode.type === 'get_screen_lock' ||
    irNode.type === 'uia_gettext' ||
    irNode.type === 'set_val' ||
    irNode.type === 'var_get';
  const seqBranchCount = isSequence ? Math.max(2, Math.min(8, Number(irNode.params?.count || 2) || 2)) : 0;
  const hasDataIn =
    irNode.type === 'if' ||
    irNode.type === 'unlock_screen' ||
    irNode.type === 'set_val' ||
    irNode.type === 'var_set';

  const conditions = Array.isArray(irNode.params?.conditions)
    ? (irNode.params.conditions as Array<Record<string, unknown>>)
    : [];

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-surface)',
        borderColor: selected
          ? '#3b82f6'
          : hasWarning
            ? '#f43f5e'
            : isPlaceholder
              ? '#f59e0b'
              : 'var(--border-main)',
        color: 'var(--text-primary)',
      }}
      className={`group min-w-[210px] max-w-[260px] rounded-xl border-2 px-3 py-2.5 shadow-lg transition-all ${
        selected ? 'ring-2 ring-blue-500/35' : ''
      }`}
    >
      {/* 流程输入引脚 */}
      {!isVarGetOnly && !isVarSetOnly && (
        <Handle
          id="EPin_Flow_In"
          type="target"
          position={Position.Left}
          style={{ top: '26%', background: '#60a5fa', width: 9, height: 9 }}
        />
      )}

      {/* 数据输入引脚 */}
      {hasDataIn && (
        <Handle
          id={
            irNode.type === 'if'
              ? 'EPin_Par|1'
              : irNode.type === 'unlock_screen'
                ? 'EPC_upass'
                : 'EPin_Par'
          }
          type="target"
          position={Position.Left}
          style={{
            top: isVarSetOnly ? '50%' : '76%',
            background: '#22c55e',
            width: 8,
            height: 8,
          }}
        />
      )}

      {/* 节点头部 */}
      <div className="flex items-center justify-between gap-2 mb-1">
        <div className="flex items-center gap-1.5 min-w-0">
          <Icon size={14} className={`${visual.accentCls} shrink-0`} />
          <span className="text-xs font-semibold truncate">{irNode.title || irNode.id}</span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <span
            style={{ backgroundColor: 'var(--bg-panel)', color: 'var(--text-muted)' }}
            className="text-[10px] px-1.5 py-0.5 rounded font-mono"
          >
            {visual.badge}
          </span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onRequestDebug(irNode.id);
            }}
            title="从该节点发起故障切片排错"
            className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-rose-500/20 text-rose-400 transition-opacity"
          >
            <Bug size={12} />
          </button>
        </div>
      </div>

      {/* 中文备注 / 模块摘要 */}
      {irNode.note && (
        <div
          style={{ color: 'var(--text-muted)' }}
          className="text-[11px] leading-snug line-clamp-2 mb-1.5"
        >
          {irNode.note}
        </div>
      )}

      {/* 徽标区：待拾取 / 硬编码警告 / 节点ID */}
      <div className="flex items-center justify-between gap-1.5 flex-wrap mt-1">
        <span style={{ color: 'var(--text-subtle)' }} className="text-[10px] font-mono">
          {irNode.id}
        </span>

        <div className="flex items-center gap-1">
          {isPlaceholder && (
            <span className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded-full bg-amber-500/15 text-amber-400 border border-amber-500/35">
              <Crosshair size={10} />
              <span>待拾取</span>
            </span>
          )}
          {hasWarning && (
            <span className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded-full bg-rose-500/15 text-rose-400 border border-rose-500/35">
              <AlertTriangle size={10} />
              <span>硬编码 {warningCount}</span>
            </span>
          )}
        </div>
      </div>

      {/* 流程输出引脚 */}
      {!isVarGetOnly &&
        !isVarSetOnly &&
        !isSequence &&
        irNode.type !== 'raise' &&
        irNode.type !== 'break' &&
        irNode.type !== 'continue' && (
          <Handle
            id="EPin_Flow_Out"
            type="source"
            position={Position.Right}
            style={{ top: '26%', background: '#60a5fa', width: 9, height: 9 }}
          />
        )}

      {/* 序列执行动态出口 */}
      {isSequence &&
        Array.from({ length: seqBranchCount }).map((_, idx) => (
          <Handle
            key={`seq_${idx + 1}`}
            id={`EPin_Flow_Out|${idx + 1}`}
            type="source"
            position={Position.Right}
            style={{
              top: `${Math.min(92, Math.round(28 + (idx * 62) / Math.max(1, seqBranchCount - 1)))}%`,
              background: '#a78bfa',
              width: 8,
              height: 8,
            }}
          />
        ))}

      {/* IF 分支真实三出口（继续主干 + 为真时 + 为假时） */}
      {isIf && (
        <>
          <div className="mt-1.5 pt-1 border-t border-gray-700/35 space-y-0.5 text-[9.5px] text-right pr-1.5 leading-tight">
            <div className="text-blue-400">继续 ●</div>
            <div className="text-emerald-400">为真时 ●</div>
            <div className="text-rose-400">为假时 ●</div>
          </div>
          <Handle
            id="EPin_Sub_Out|1"
            type="source"
            position={Position.Right}
            style={{ top: '69%', background: '#34d399', width: 8, height: 8 }}
            title="条件为真 (为真时)"
          />
          <Handle
            id="EPin_Sub_Out|2"
            type="source"
            position={Position.Right}
            style={{ top: '86%', background: '#f87171', width: 8, height: 8 }}
            title="条件为假 (为假时)"
          />
          {conditions.length > 1 &&
            conditions.slice(1).map((_, idx) => (
              <Handle
                key={`sub_${idx + 3}`}
                id={`EPin_Sub_Out|${idx + 3}`}
                type="source"
                position={Position.Right}
                style={{ top: `${Math.min(94, 62 + idx * 14)}%`, background: '#fbbf24', width: 8, height: 8 }}
              />
            ))}
        </>
      )}

      {/* Try / 循环分支出口 */}
      {isTry && (
        <>
          <Handle
            id="EPin_Flow_Out1"
            type="source"
            position={Position.Right}
            style={{ top: '50%', background: '#34d399', width: 8, height: 8 }}
          />
          <Handle
            id="EPin_Flow_Out2"
            type="source"
            position={Position.Right}
            style={{ top: '70%', background: '#f87171', width: 8, height: 8 }}
          />
          <Handle
            id="EPin_Flow_Out3"
            type="source"
            position={Position.Right}
            style={{ top: '90%', background: '#38bdf8', width: 8, height: 8 }}
          />
        </>
      )}

      {isForOrWhile && (
        <>
          <Handle
            id="EPin_Sub_Out1"
            type="source"
            position={Position.Right}
            style={{ top: '55%', background: '#a78bfa', width: 8, height: 8 }}
          />
          <Handle
            id="EPin_Sub_Out2"
            type="source"
            position={Position.Right}
            style={{ top: '78%', background: '#9ca3af', width: 8, height: 8 }}
          />
        </>
      )}

      {/* 数据输出引脚 */}
      {hasDataOut && (
        <Handle
          id={irNode.type === 'var_get' || irNode.type === 'set_val' ? 'EPin_Ret' : 'EPin_Ret1'}
          type="source"
          position={Position.Right}
          style={{
            top: isVarGetOnly ? '50%' : '82%',
            background: '#22c55e',
            width: 8,
            height: 8,
          }}
        />
      )}
    </div>
  );
}

export const RpaFlowNode = memo(RpaFlowNodeComponent);
export default RpaFlowNode;
