// src/pages/RPAWorkbench/components/ExportManualModal.tsx
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  FileText,
  NotebookPen,
  Download,
  Copy,
  Check,
  X,
  ExternalLink,
  AlertTriangle,
  Users,
  FlaskConical,
  Wrench,
  FileSpreadsheet,
} from 'lucide-react';
import { rpaApi } from '../../../utils/rpaApi';
import { useRpaStore } from '../../../store/useRpaStore';
import type { RpaManualExportResult, RpaManualType } from '../../../types/rpa';
import MarkdownMessage from './MarkdownMessage';

interface ExportManualModalProps {
  open: boolean;
  onClose: () => void;
}

const MANUAL_TABS: Array<{
  type: RpaManualType;
  label: string;
  desc: string;
  icon: typeof Users;
}> = [
  { type: 'user', label: '用户使用手册', desc: '整体流程、怎么用、输入/输出与注意事项', icon: Users },
  { type: 'test', label: '开发测试手册', desc: '面向研发/测试：用例矩阵、契约与审计', icon: FlaskConical },
  { type: 'ops', label: '运维部署手册', desc: '面向实施/运维：依赖、云端变量与排错', icon: Wrench },
  { type: 'sit', label: 'SIT 测试报告', desc: '7 页签标准 SIT 测试报告（支持导出 Excel）', icon: FileSpreadsheet },
];

function decodeBase64ToBytes(b64: string): Uint8Array {
  const clean = b64.replace(/\s+/g, '');
  const binary = atob(clean);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.style.display = 'none';
  a.rel = 'noopener';
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  // 延迟释放 ObjectURL，避免浏览器异步接管下载前被过早撤销导致下载失效
  window.setTimeout(() => {
    a.remove();
    URL.revokeObjectURL(url);
  }, 10000);
}

function formatManualError(err: unknown, fallback: string): string {
  const raw = err instanceof Error ? err.message : fallback;
  if (raw.includes('manual_type 必须为')) {
    return `${raw}（提示：云端后端尚未更新至最新版，请先执行后端同步脚本覆盖 doc_generator.py 与 rpa.py 并重启 netdisk）`;
  }
  return raw;
}

export default function ExportManualModal({ open, onClose }: ExportManualModalProps) {
  const navigate = useNavigate();
  const { detail, showToast } = useRpaStore();

  const [manualType, setManualType] = useState<RpaManualType>('user');
  const [customTitle, setCustomTitle] = useState('');
  const titleEditedRef = useRef(false);
  const [folderName, setFolderName] = useState('RPA 交付手册');
  const [includeModules, setIncludeModules] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [isSavingNote, setIsSavingNote] = useState(false);
  const [isDownloadingDocx, setIsDownloadingDocx] = useState(false);
  const [isDownloadingXlsx, setIsDownloadingXlsx] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [preview, setPreview] = useState<RpaManualExportResult | null>(null);

  const projectId = detail?.project.id || '';
  const projectName = detail?.project.name || '';

  useEffect(() => {
    if (!open || !projectId) return;
    let cancelled = false;
    (async () => {
      setIsLoading(true);
      setErrorMsg(null);
      try {
        const res = await rpaApi.exportProjectManual(projectId, {
          manual_type: manualType,
          save_to_notes: false,
          include_module_code_pages: includeModules,
        });
        if (!cancelled) {
          setPreview(res);
          if (!titleEditedRef.current) {
            setCustomTitle(res.title);
          }
        }
      } catch (err) {
        if (!cancelled) {
          const msg = formatManualError(err, '生成交付手册失败');
          setErrorMsg(msg);
          showToast('err', msg);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, projectId, manualType, includeModules, showToast]);

  if (!open || !detail) return null;

  const effectiveTitle = (customTitle || preview?.title || '').trim();

  const handleSelectTab = (nextType: RpaManualType) => {
    setManualType(nextType);
    titleEditedRef.current = false;
    setPreview(null);
    setErrorMsg(null);
  };

  const handleSaveToNotes = async () => {
    setIsSavingNote(true);
    setErrorMsg(null);
    try {
      const res = await rpaApi.exportProjectManual(projectId, {
        manual_type: manualType,
        title: effectiveTitle || undefined,
        save_to_notes: true,
        folder_name: folderName.trim() || 'RPA 交付手册',
        include_module_code_pages: includeModules,
      });
      setPreview(res);
      showToast('ok', `已写入云端笔记「${res.saved_note?.title || res.title}」`);
    } catch (err) {
      const msg = formatManualError(err, '写入云端笔记失败');
      setErrorMsg(msg);
      showToast('err', msg);
    } finally {
      setIsSavingNote(false);
    }
  };

  const handleDownloadMd = () => {
    if (!preview) return;
    setErrorMsg(null);
    try {
      const blob = new Blob([preview.manual_markdown], { type: 'text/markdown;charset=utf-8' });
      const filename = `${(effectiveTitle || preview.title || projectName || 'RPA_Manual').replace(/[<>:"/\\|?*]/g, '_')}.md`;
      triggerBlobDownload(blob, filename);
      showToast('ok', `已开始下载 Markdown：${filename}`);
    } catch (err) {
      const msg = formatManualError(err, '导出 .md 失败');
      setErrorMsg(msg);
      showToast('err', msg);
    }
  };

  const handleDownloadDocx = async () => {
    setIsDownloadingDocx(true);
    setErrorMsg(null);
    try {
      const res = await rpaApi.exportProjectManual(projectId, {
        manual_type: manualType,
        title: effectiveTitle || undefined,
        save_to_notes: false,
        include_module_code_pages: includeModules,
        include_docx: true,
      });
      if (!res.docx_base64) {
        const msg = '未获取到 Word 文档数据';
        setErrorMsg(msg);
        showToast('err', msg);
        return;
      }
      const bytes = decodeBase64ToBytes(res.docx_base64);
      const blob = new Blob([bytes.buffer as ArrayBuffer], {
        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      });
      const filename = res.docx_filename || 'RPA_Manual.docx';
      triggerBlobDownload(blob, filename);
      showToast('ok', `已导出原生 Word 文档：${filename}`);
    } catch (err) {
      const msg = formatManualError(err, '导出 .docx 失败');
      setErrorMsg(msg);
      showToast('err', msg);
    } finally {
      setIsDownloadingDocx(false);
    }
  };

  const handleDownloadXlsx = async () => {
    setIsDownloadingXlsx(true);
    setErrorMsg(null);
    try {
      const res = await rpaApi.exportProjectManual(projectId, {
        manual_type: 'sit',
        title: effectiveTitle || undefined,
        save_to_notes: false,
        include_module_code_pages: false,
        include_xlsx: true,
      });
      if (!res.xlsx_base64) {
        const msg = '未获取到 SIT Excel 报告数据（若刚升级前端，请确认云端后端已同步最新 doc_generator.py 与 rpa.py）';
        setErrorMsg(msg);
        showToast('err', msg);
        return;
      }
      const bytes = decodeBase64ToBytes(res.xlsx_base64);
      const blob = new Blob([bytes.buffer as ArrayBuffer], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const filename = res.xlsx_filename || 'RPA_SIT_Report.xlsx';
      triggerBlobDownload(blob, filename);
      showToast('ok', `已导出 SIT Excel 测试报告：${filename}`);
    } catch (err) {
      const msg = formatManualError(err, '导出 .xlsx 失败');
      setErrorMsg(msg);
      showToast('err', msg);
    } finally {
      setIsDownloadingXlsx(false);
    }
  };

  const handleCopyMd = async () => {
    if (!preview) return;
    try {
      await navigator.clipboard.writeText(preview.manual_markdown);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      showToast('err', '复制失败');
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
        className="w-full max-w-4xl max-h-[92vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-bold text-sm">
            <FileText size={17} className="text-blue-400" />
            <span>Flow-to-Doc 自动生成分受众交付手册</span>
          </div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-white">
            <X size={16} />
          </button>
        </div>

        {/* 4 类交付文档切换 Tab */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
          {MANUAL_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = manualType === tab.type;
            return (
              <button
                key={tab.type}
                type="button"
                onClick={() => handleSelectTab(tab.type)}
                style={
                  active
                    ? undefined
                    : {
                        backgroundColor: 'var(--bg-input)',
                        borderColor: 'var(--border-main)',
                        color: 'var(--text-secondary)',
                      }
                }
                className={`rounded-xl border px-3 py-2 text-left transition-colors ${
                  active
                    ? 'bg-blue-600/20 border-blue-500/60 text-blue-400'
                    : 'hover:border-blue-500/40'
                }`}
              >
                <div className="flex items-center gap-1.5 text-xs font-semibold">
                  <Icon size={13} />
                  <span>{tab.label}</span>
                </div>
                <div style={{ color: 'var(--text-muted)' }} className="text-[10px] mt-0.5 truncate">
                  {tab.desc}
                </div>
              </button>
            );
          })}
        </div>

        {/* 参数选项栏 */}
        <div
          style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
          className="rounded-xl border p-3 grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs items-end"
        >
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              手册标题
            </label>
            <input
              value={customTitle}
              onChange={(e) => {
                setCustomTitle(e.target.value);
                titleEditedRef.current = true;
              }}
              placeholder={`${projectName} - 手册`}
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5"
            />
          </div>
          <div>
            <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
              归档云端笔记文件夹
            </label>
            <input
              value={folderName}
              onChange={(e) => setFolderName(e.target.value)}
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
              className="w-full rounded-lg border px-2.5 py-1.5"
            />
          </div>
          <label className="inline-flex items-center gap-1.5 cursor-pointer select-none pb-1.5">
            <input
              type="checkbox"
              checked={includeModules}
              onChange={(e) => setIncludeModules(e.target.checked)}
            />
            <span>写入笔记时附带 `modules/*.py` 代码页签</span>
          </label>
        </div>

        {/* 统计徽标 + 笔记写入成功直达条 */}
        {preview && (
          <div className="flex items-center justify-between gap-2 flex-wrap text-[11px]">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="px-2 py-0.5 rounded-full bg-blue-500/15 text-blue-400">
                子流程 {preview.stats.subflow_count}
              </span>
              <span className="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-400">
                节点 {preview.stats.node_count}
              </span>
              <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400">
                模块 {preview.stats.module_count}
              </span>
              <span className="px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-400">
                参数 {preview.stats.config_count}
              </span>
              {preview.stats.hardcode_warning_count > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-400 inline-flex items-center gap-1">
                  <AlertTriangle size={11} />
                  <span>硬编码审计 {preview.stats.hardcode_warning_count} 条</span>
                </span>
              )}
            </div>

            {preview.saved_note && (
              <button
                type="button"
                onClick={() => {
                  onClose();
                  navigate('/notes');
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600/20 border border-emerald-500/40 text-emerald-400 font-medium hover:bg-emerald-600/30"
              >
                <span>已存入「{preview.saved_note.folder_name}」，前往云端笔记查看</span>
                <ExternalLink size={12} />
              </button>
            )}
          </div>
        )}

        {/* 弹窗内显式错误提示条 */}
        {errorMsg && (
          <div className="rounded-xl border border-rose-500/45 bg-rose-500/15 px-3 py-2 text-xs text-rose-300 flex items-start gap-2">
            <AlertTriangle size={14} className="shrink-0 mt-0.5 text-rose-400" />
            <span className="leading-relaxed">{errorMsg}</span>
          </div>
        )}

        {/* 手册渲染预览区 */}
        <div
          style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-main)' }}
          className="flex-1 rounded-xl border p-4 overflow-y-auto min-h-[240px]"
        >
          {isLoading || !preview ? (
            <div style={{ color: 'var(--text-muted)' }} className="text-center py-12 text-xs">
              正在从 Flow IR、Python 模块与双层参数账本生成「{MANUAL_TABS.find((t) => t.type === manualType)?.label}」...
            </div>
          ) : (
            <MarkdownMessage content={preview.manual_markdown} />
          )}
        </div>

        {/* 底部操作按钮 */}
        <div className="flex items-center justify-between gap-2 flex-wrap pt-1">
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              disabled={!preview}
              onClick={() => void handleCopyMd()}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="px-3 py-1.5 rounded-lg border text-xs inline-flex items-center gap-1.5 disabled:opacity-40"
            >
              {copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
              <span>{copied ? '已复制 Markdown' : '复制 Markdown'}</span>
            </button>
            <button
              type="button"
              disabled={!preview}
              onClick={handleDownloadMd}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="px-3 py-1.5 rounded-lg border text-xs inline-flex items-center gap-1.5 disabled:opacity-40"
            >
              <Download size={13} />
              <span>下载 .md</span>
            </button>
            <button
              type="button"
              disabled={!preview || isDownloadingDocx}
              onClick={() => void handleDownloadDocx()}
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="px-3 py-1.5 rounded-lg border text-xs inline-flex items-center gap-1.5 disabled:opacity-40 hover:border-blue-500"
              title="将标题、表格、加粗、引用与代码块编译为原生 Word OOXML 排版（不含 Markdown 原始符号）"
            >
              <Download size={13} className="text-blue-400" />
              <span>{isDownloadingDocx ? '排版打包中...' : '导出 Word (.docx)'}</span>
            </button>
            {manualType === 'sit' && (
              <button
                type="button"
                disabled={!preview || isDownloadingXlsx}
                onClick={() => void handleDownloadXlsx()}
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="px-3 py-1.5 rounded-lg border text-xs inline-flex items-center gap-1.5 disabled:opacity-40 hover:border-emerald-500 text-emerald-400 font-medium"
                title="导出包含 說明/前置條件/測試數據/測試用例/缺陷記錄/結果匯總/待確認事項 的 7 页签标准 SIT 测试报告（含统计公式）"
              >
                <FileSpreadsheet size={13} />
                <span>{isDownloadingXlsx ? '生成表格中...' : '导出 SIT Excel (.xlsx)'}</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="px-3 py-1.5 rounded-lg text-xs text-gray-400">
              关闭
            </button>
            <button
              type="button"
              disabled={!preview || isSavingNote}
              onClick={() => void handleSaveToNotes()}
              className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium inline-flex items-center gap-1.5"
            >
              <NotebookPen size={13} />
              <span>{isSavingNote ? '正在写入...' : '一键写入云端笔记'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
