// src/pages/RPAWorkbench/components/ServiceLogModal.tsx
import { useEffect, useState } from 'react';
import { Activity, RefreshCw, Trash2, X, Clock, Search } from 'lucide-react';
import { rpaApi } from '../../../utils/rpaApi';
import { useRpaStore } from '../../../store/useRpaStore';
import type { RpaServiceLogItem } from '../../../types/rpa';

interface ServiceLogModalProps {
  open: boolean;
  onClose: () => void;
}

const STATUS_BADGE: Record<string, string> = {
  ok: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  started: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
  warn: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  cancelled: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  error: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
};

export default function ServiceLogModal({ open, onClose }: ServiceLogModalProps) {
  const { showToast } = useRpaStore();
  const [logs, setLogs] = useState<RpaServiceLogItem[]>([]);
  const [retentionDays, setRetentionDays] = useState(1);
  const [logFiles, setLogFiles] = useState<string[]>([]);
  const [serviceFilter, setServiceFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [queryText, setQueryText] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    (async () => {
      setIsLoading(true);
      try {
        const res = await rpaApi.getServiceLogs({
          limit: 200,
          service: serviceFilter || undefined,
          status: statusFilter || undefined,
          q: queryText.trim() || undefined,
        });
        if (!cancelled) {
          setLogs(res.logs || []);
          setRetentionDays(res.retention_days || 1);
          setLogFiles(res.log_files || []);
        }
      } catch (err) {
        if (!cancelled) {
          showToast('err', err instanceof Error ? err.message : '加载服务日志失败');
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, serviceFilter, statusFilter, queryText, reloadTick, showToast]);

  if (!open) return null;

  const handleClear = async () => {
    if (!window.confirm('确认清空全部当前服务日志？')) return;
    try {
      await rpaApi.clearServiceLogs(false);
      showToast('ok', '服务日志已清空');
      setReloadTick((n) => n + 1);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '清理失败');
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
        className="w-full max-w-5xl max-h-[90vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-bold text-sm">
            <Activity size={17} className="text-blue-400" />
            <span>服务调用日志（云端网关 + 本地 agy 桥接）</span>
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 text-[11px] font-normal">
              <Clock size={11} />
              <span>默认保留 {retentionDays} 天自动清理</span>
            </span>
          </div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-white">
            <X size={16} />
          </button>
        </div>

        {/* 筛选条 */}
        <div className="flex items-center gap-2 flex-wrap text-xs">
          <select
            value={serviceFilter}
            onChange={(e) => setServiceFilter(e.target.value)}
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-lg border px-2.5 py-1.5"
          >
            <option value="">全部服务</option>
            <option value="agy_bridge">agy_bridge (本地CLI)</option>
            <option value="bridge_ws">bridge_ws (WS连线)</option>
            <option value="chat_job">chat_job (对话任务)</option>
            <option value="compiler">compiler (编译/反编译)</option>
            <option value="rpa_api">rpa_api (控制指令)</option>
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-lg border px-2.5 py-1.5"
          >
            <option value="">全部状态</option>
            <option value="ok">成功 (ok)</option>
            <option value="started">开始 (started)</option>
            <option value="warn">警告 (warn)</option>
            <option value="cancelled">取消 (cancelled)</option>
            <option value="error">错误 (error)</option>
          </select>

          <div className="relative flex-1 min-w-[180px]">
            <Search size={13} className="absolute left-2.5 top-2 text-gray-400" />
            <input
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              placeholder="搜索 task_id / 模型 / 报错信息..."
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border pl-8 pr-3 py-1.5"
            />
          </div>

          <button
            type="button"
            onClick={() => setReloadTick((n) => n + 1)}
            disabled={isLoading}
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border hover:border-blue-500/60"
          >
            <RefreshCw size={12} className={isLoading ? 'animate-spin' : ''} />
            <span>刷新</span>
          </button>

          <button
            type="button"
            onClick={() => void handleClear()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 text-rose-300 hover:bg-rose-500/25"
          >
            <Trash2 size={12} />
            <span>立即清空</span>
          </button>
        </div>

        {/* 日志列表表格 */}
        <div
          style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-main)' }}
          className="flex-1 rounded-xl border overflow-auto min-h-[260px]"
        >
          {logs.length === 0 ? (
            <div style={{ color: 'var(--text-muted)' }} className="text-center py-14 text-xs">
              {isLoading ? '正在读取日志...' : '暂无符合条件的服务日志'}
            </div>
          ) : (
            <table className="w-full text-left border-collapse text-[11px]">
              <thead
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className="sticky top-0 border-b text-[10px] uppercase tracking-wider"
              >
                <tr>
                  <th className="py-2 px-3 whitespace-nowrap">时间</th>
                  <th className="py-2 px-2.5 whitespace-nowrap">服务</th>
                  <th className="py-2 px-2.5 whitespace-nowrap">动作</th>
                  <th className="py-2 px-2.5 whitespace-nowrap">状态</th>
                  <th className="py-2 px-2.5 whitespace-nowrap">耗时</th>
                  <th className="py-2 px-3">详情 / Task ID</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((item, idx) => {
                  const badgeCls =
                    STATUS_BADGE[item.status] || 'bg-slate-500/15 text-slate-300 border-slate-500/30';
                  return (
                    <tr
                      key={`${item.ts_epoch}_${idx}`}
                      style={{ borderColor: 'var(--border-subtle)' }}
                      className="border-b hover:bg-white/5"
                    >
                      <td style={{ color: 'var(--text-muted)' }} className="py-1.5 px-3 font-mono whitespace-nowrap">
                        {item.ts}
                      </td>
                      <td className="py-1.5 px-2.5 font-mono text-blue-400 whitespace-nowrap">
                        {item.service}
                      </td>
                      <td className="py-1.5 px-2.5 font-mono whitespace-nowrap">
                        {item.action}
                      </td>
                      <td className="py-1.5 px-2.5 whitespace-nowrap">
                        <span className={`px-1.5 py-0.5 rounded border text-[10px] font-mono ${badgeCls}`}>
                          {item.status}
                        </span>
                      </td>
                      <td style={{ color: 'var(--text-muted)' }} className="py-1.5 px-2.5 font-mono whitespace-nowrap">
                        {item.duration_ms != null ? `${Math.round(item.duration_ms)} ms` : '-'}
                      </td>
                      <td className="py-1.5 px-3 font-mono break-all">
                        {item.task_id && (
                          <span className="text-indigo-400 mr-1.5">[{item.task_id}]</span>
                        )}
                        <span style={{ color: 'var(--text-secondary)' }}>
                          {JSON.stringify(item.detail || {})}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        <div style={{ color: 'var(--text-muted)' }} className="flex items-center justify-between text-[11px]">
          <span>当前保留日志文件：{logFiles.length > 0 ? logFiles.join(', ') : '暂无'}</span>
          <span>共显示 {logs.length} 条记录（本地 bridge 日志同步保存在 logs/service_*.log）</span>
        </div>
      </div>
    </div>
  );
}
