// src/pages/RPAWorkbench/components/CompileResultModal.tsx
import { useState } from 'react';
import {
  CheckCircle2,
  ClipboardCopy,
  AlertTriangle,
  ListChecks,
  X,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import type { CompileResult } from '../../../types/rpa';
import { SyntaxHighlightEditor } from '../../../components/notes/SyntaxHighlightEditor';

interface CompileResultModalProps {
  result: CompileResult | null;
  copied: boolean;
  onClose: () => void;
}

export default function CompileResultModal({
  result,
  copied,
  onClose,
}: CompileResultModalProps) {
  const [showRawJson, setShowRawJson] = useState(false);
  const [manualCopied, setManualCopied] = useState(false);

  if (!result) return null;

  const jsonString = JSON.stringify(result.flow_copy, null, 4);

  const handleCopyAgain = async () => {
    try {
      await navigator.clipboard.writeText(jsonString);
      setManualCopied(true);
      window.setTimeout(() => setManualCopied(false), 2000);
    } catch {
      // ignore
    }
  };

  return (
    <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
      <div
        style={{
          backgroundColor: 'var(--bg-surface)',
          borderColor: 'var(--border-main)',
          color: 'var(--text-primary)',
        }}
        className="w-full max-w-2xl max-h-[85vh] rounded-2xl border shadow-2xl flex flex-col overflow-hidden"
      >
        <div
          style={{ borderColor: 'var(--border-subtle)' }}
          className="px-5 py-3.5 border-b flex items-center justify-between"
        >
          <div className="flex items-center gap-2 font-bold text-sm">
            <CheckCircle2 size={17} className="text-emerald-400" />
            <span>已编译为艺赛旗 flow_copy 组件</span>
            <span className="text-[11px] font-normal px-2 py-0.5 rounded-full bg-blue-500/15 text-blue-400">
              {result.stats.compiled_nodes} 节点 / {result.stats.compiled_edges} 连线
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-gray-400 hover:text-white p-1 rounded-lg"
          >
            <X size={16} />
          </button>
        </div>

        <div className="p-5 overflow-y-auto space-y-4 text-xs">
          {/* 剪贴板写入提示 */}
          <div
            className={`rounded-xl p-3 border flex items-center justify-between gap-3 ${
              copied || manualCopied
                ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-300'
                : 'bg-amber-500/10 border-amber-500/35 text-amber-300'
            }`}
          >
            <span>
              {copied || manualCopied
                ? '组件 JSON 已写入系统剪贴板，请直接切换至艺赛旗 RPA 设计器画布按 Ctrl+V 粘贴！'
                : '浏览器未自动授权写入剪贴板，请点击右侧按钮手动复制。'}
            </span>
            <button
              type="button"
              onClick={handleCopyAgain}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium shrink-0"
            >
              <ClipboardCopy size={13} />
              <span>{manualCopied ? '已复制' : '复制 JSON'}</span>
            </button>
          </div>

          {/* 《人工补线清单》 */}
          <div>
            <div className="flex items-center gap-1.5 font-semibold mb-2 text-amber-400">
              <ListChecks size={15} />
              <span>《人工补线与拾取清单》（{result.manual_checklist.length} 项）</span>
            </div>
            {result.manual_checklist.length === 0 ? (
              <div
                style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                className="rounded-xl border p-3"
              >
                无需人工补线或元素拾取，所有节点与连线均已完整闭环。
              </div>
            ) : (
              <div className="space-y-1.5">
                {result.manual_checklist.map((item, idx) => (
                  <div
                    key={`${item.node_id}_${idx}`}
                    style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                    className="rounded-xl border px-3 py-2 flex items-start gap-2"
                  >
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 font-mono shrink-0 mt-0.5">
                      {item.kind}
                    </span>
                    <span className="leading-relaxed">{item.action}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 硬编码告警 */}
          {result.hardcode_warnings.length > 0 && (
            <div>
              <div className="flex items-center gap-1.5 font-semibold mb-2 text-rose-400">
                <AlertTriangle size={15} />
                <span>编译期硬编码告警（{result.hardcode_warnings.length} 项）</span>
              </div>
              <div className="space-y-1.5">
                {result.hardcode_warnings.map((w, idx) => (
                  <div
                    key={`${w.rule}_${idx}`}
                    className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 space-y-0.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-rose-300">
                        [{w.severity.toUpperCase()}] {w.location}
                      </span>
                      <code className="text-[11px] font-mono text-rose-200">{w.match}</code>
                    </div>
                    <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                      {w.suggestion}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 折叠源码预览 */}
          <div>
            <button
              type="button"
              onClick={() => setShowRawJson((prev) => !prev)}
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              className="w-full px-3 py-2 rounded-xl border flex items-center justify-between text-xs font-medium"
            >
              <span>查看 flow_copy 原始 JSON（{jsonString.length} 字符）</span>
              {showRawJson ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            </button>
            {showRawJson && (
              <div className="mt-2 h-64">
                <SyntaxHighlightEditor
                  value={jsonString}
                  onChange={() => {}}
                  language="json"
                  readOnly
                />
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
