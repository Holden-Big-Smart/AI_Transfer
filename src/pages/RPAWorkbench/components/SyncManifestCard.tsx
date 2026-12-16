// src/pages/RPAWorkbench/components/SyncManifestCard.tsx
import {
  CheckSquare,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  GitBranch,
  ListChecks,
  Settings2,
  Square as UncheckedBox,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import type { RpaSyncManifest } from '../../../types/rpa';

interface SyncManifestCardProps {
  messageId: string;
  manifest: RpaSyncManifest;
}

export default function SyncManifestCard({ messageId, manifest }: SyncManifestCardProps) {
  const {
    syncedManifestKeys,
    toggleSyncManifestItem,
    markSyncManifestAllDone,
    copyModuleNameAndCode,
    copySubflowNameAndFlowCopy,
    enterSubflowCanvas,
    exportCurrentProjectIsearchZip,
  } = useRpaStore();

  if (!manifest?.has_changes) return null;

  const allKeys: string[] = [
    ...manifest.modules_changed.map((m) => `${messageId}::mod::${m.filename}`),
    ...manifest.subflows_changed.map((sf) => `${messageId}::sf::${sf.subflow_id}`),
    ...manifest.configs_changed.map((c) => `${messageId}::cfg::${c.kind}.${c.section}.${c.key_name}`),
    ...(manifest.main_flow_changed ? [`${messageId}::main`] : []),
  ];
  const doneCount = allKeys.filter((k) => Boolean(syncedManifestKeys[k])).length;
  const allDone = allKeys.length > 0 && doneCount === allKeys.length;

  return (
    <div
      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
      className="rounded-lg border p-2 space-y-1.5 text-[10px]"
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="inline-flex items-center gap-1 font-semibold text-cyan-300">
          <ListChecks size={11} />
          <span>设计器同步修改清单</span>
          <span
            className={`px-1.5 py-0.2 rounded font-mono text-[9px] ${
              allDone
                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                : 'bg-cyan-500/15 text-cyan-300 border border-cyan-500/35'
            }`}
          >
            {doneCount}/{allKeys.length} 已同步
          </span>
        </span>
        <div className="flex items-center gap-1.5 shrink-0">
          {!allDone && allKeys.length > 0 && (
            <button
              type="button"
              onClick={() => markSyncManifestAllDone(allKeys)}
              className="px-1.5 py-0.5 rounded bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-300 transition-colors"
              title="将本轮全部修改项标记为已同步至艺赛旗设计器"
            >
              全部标已同步
            </button>
          )}
          <button
            type="button"
            onClick={() => void exportCurrentProjectIsearchZip()}
            className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-blue-600/20 hover:bg-blue-600/30 border border-blue-500/40 text-blue-300 transition-colors"
            title="导出完整原生艺赛旗工程 (.zip)，解压后直接用 RPAStudio 打开（免逐个复制）"
          >
            <Download size={10} />
            <span>导出原生工程</span>
          </button>
        </div>
      </div>

      {/* 1. Python 模块变更 */}
      {manifest.modules_changed.length > 0 && (
        <div className="space-y-1">
          {manifest.modules_changed.map((mod) => {
            const key = `${messageId}::mod::${mod.filename}`;
            const checked = Boolean(syncedManifestKeys[key]);
            return (
              <div
                key={key}
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-surface)' }}
                className={`rounded border px-2 py-1 flex items-center justify-between gap-2 ${
                  checked ? 'opacity-65' : ''
                }`}
              >
                <div className="flex items-center gap-1.5 min-w-0">
                  <button
                    type="button"
                    onClick={() => toggleSyncManifestItem(key)}
                    className="text-cyan-400 shrink-0"
                    title={checked ? '取消已同步标记' : '标记为已同步'}
                  >
                    {checked ? <CheckSquare size={12} /> : <UncheckedBox size={12} />}
                  </button>
                  <FileCode2 size={11} className="text-blue-400 shrink-0" />
                  <span
                    className={`px-1 rounded text-[9px] shrink-0 ${
                      mod.action === 'added'
                        ? 'bg-emerald-500/18 text-emerald-300'
                        : 'bg-amber-500/18 text-amber-300'
                    }`}
                  >
                    {mod.action === 'added' ? '新增模块' : '更新模块'}
                  </span>
                  <span
                    className={`font-mono font-medium truncate ${checked ? 'line-through' : ''}`}
                    title={mod.summary || mod.filename}
                  >
                    {mod.bare_name}
                  </span>
                  <span className="font-mono text-[9px] text-emerald-400 shrink-0">
                    +{mod.added_lines}
                  </span>
                  {mod.removed_lines > 0 && (
                    <span className="font-mono text-[9px] text-rose-400 shrink-0">
                      -{mod.removed_lines}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    void copyModuleNameAndCode(mod.filename).then((ok) => {
                      if (ok && !checked) toggleSyncManifestItem(key);
                    });
                  }}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-emerald-300 shrink-0 transition-colors"
                  title={`第1次 Ctrl+V 贴模块名「${mod.bare_name}」，第2次贴源码`}
                >
                  <Copy size={9} />
                  <span>复制名+码</span>
                </button>
              </div>
            );
          })}
        </div>
      )}

      {/* 2. 子流程画布变更 */}
      {manifest.subflows_changed.length > 0 && (
        <div className="space-y-1">
          {manifest.subflows_changed.map((sf) => {
            const key = `${messageId}::sf::${sf.subflow_id}`;
            const checked = Boolean(syncedManifestKeys[key]);
            const nodeHighlights = [
              ...sf.added_nodes.slice(0, 2).map((n) => `+${n.title}`),
              ...sf.modified_nodes.slice(0, 2).map((n) => `改:${n.title}`),
              ...sf.removed_nodes.slice(0, 2).map((n) => `-${n.title}`),
            ];
            return (
              <div
                key={key}
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-surface)' }}
                className={`rounded border px-2 py-1 space-y-0.5 ${checked ? 'opacity-65' : ''}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <button
                      type="button"
                      onClick={() => toggleSyncManifestItem(key)}
                      className="text-cyan-400 shrink-0"
                    >
                      {checked ? <CheckSquare size={12} /> : <UncheckedBox size={12} />}
                    </button>
                    <GitBranch size={11} className="text-violet-400 shrink-0" />
                    <span
                      className={`px-1 rounded text-[9px] shrink-0 ${
                        sf.action === 'added'
                          ? 'bg-emerald-500/18 text-emerald-300'
                          : 'bg-violet-500/18 text-violet-300'
                      }`}
                    >
                      {sf.action === 'added' ? '新建子流程' : '更新子流程'}
                    </span>
                    <span className={`font-mono font-medium truncate ${checked ? 'line-through' : ''}`}>
                      {sf.name}
                    </span>
                    <span style={{ color: 'var(--text-muted)' }} className="truncate">
                      ({sf.sync_hint})
                    </span>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      onClick={() => enterSubflowCanvas(sf.subflow_id)}
                      style={{ borderColor: 'var(--border-main)', color: 'var(--text-secondary)' }}
                      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded border hover:text-blue-400 hover:border-blue-500/50 transition-colors"
                      title="跳转到该子流程画布"
                    >
                      <ExternalLink size={9} />
                      <span>画布</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        void copySubflowNameAndFlowCopy(sf.subflow_id).then((ok) => {
                          if (ok && !checked) toggleSyncManifestItem(key);
                        });
                      }}
                      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-blue-600/20 hover:bg-blue-600/35 border border-blue-500/40 text-blue-300 transition-colors"
                      title="复制子流程英文名与完整 flow_copy 组件 JSON"
                    >
                      <Copy size={9} />
                      <span>复制流程</span>
                    </button>
                  </div>
                </div>
                {nodeHighlights.length > 0 && (
                  <div style={{ color: 'var(--text-muted)' }} className="pl-5 text-[9px] truncate">
                    节点明细：{nodeHighlights.join(' | ')}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 3. 配置与参数变更 */}
      {manifest.configs_changed.length > 0 && (
        <div className="space-y-1">
          {manifest.configs_changed.map((cfg) => {
            const key = `${messageId}::cfg::${cfg.kind}.${cfg.section}.${cfg.key_name}`;
            const checked = Boolean(syncedManifestKeys[key]);
            return (
              <div
                key={key}
                style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-surface)' }}
                className={`rounded border px-2 py-1 flex items-center justify-between gap-2 ${
                  checked ? 'opacity-65' : ''
                }`}
              >
                <div className="flex items-center gap-1.5 min-w-0">
                  <button
                    type="button"
                    onClick={() => toggleSyncManifestItem(key)}
                    className="text-cyan-400 shrink-0"
                  >
                    {checked ? <CheckSquare size={12} /> : <UncheckedBox size={12} />}
                  </button>
                  <Settings2 size={11} className="text-amber-400 shrink-0" />
                  <span className="px-1 rounded bg-amber-500/15 text-amber-300 text-[9px] shrink-0">
                    {cfg.kind}
                  </span>
                  <span className={`font-mono truncate ${checked ? 'line-through' : ''}`}>
                    [{cfg.section}] {cfg.key_name}
                    {cfg.default_value ? ` = ${cfg.default_value}` : ''}
                  </span>
                </div>
                <span style={{ color: 'var(--text-muted)' }} className="text-[9px] truncate max-w-[140px]">
                  {cfg.description || (cfg.action === 'added' ? '新增配置' : '更新配置')}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {/* 4. Main 主画布变更 */}
      {manifest.main_flow_changed && (
        <div
          style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-surface)' }}
          className={`rounded border px-2 py-1 flex items-center gap-1.5 ${
            syncedManifestKeys[`${messageId}::main`] ? 'opacity-65' : ''
          }`}
        >
          <button
            type="button"
            onClick={() => toggleSyncManifestItem(`${messageId}::main`)}
            className="text-cyan-400 shrink-0"
          >
            {syncedManifestKeys[`${messageId}::main`] ? (
              <CheckSquare size={12} />
            ) : (
              <UncheckedBox size={12} />
            )}
          </button>
          <span className={syncedManifestKeys[`${messageId}::main`] ? 'line-through' : ''}>
            {manifest.main_flow_summary || 'Main 主画布子流程编排已更新'}
          </span>
        </div>
      )}
    </div>
  );
}
