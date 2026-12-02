// src/components/common/ViewStatePanel.tsx
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';

export interface ViewStatePanelProps {
  status: 'loading' | 'error';
  title?: string;
  message?: string;
  onRetry?: () => void;
  retryLabel?: string;
  compact?: boolean;
  className?: string;
}

export default function ViewStatePanel({
  status,
  title,
  message,
  onRetry,
  retryLabel = '重新加载',
  compact = false,
  className = ''
}: ViewStatePanelProps) {
  const isError = status === 'error';
  const heading = title || (isError ? '数据加载失败' : '正在加载中...');
  const subtitle =
    message ||
    (isError ? '网络连接异常或服务暂时不可用，请稍后重试' : '正在同步云端数据，请稍候');

  return (
    <div
      className={`w-full flex flex-col items-center justify-center text-center select-none ${
        compact ? 'py-8 px-4 gap-2' : 'py-16 px-6 gap-3 min-h-[220px]'
      } ${className}`}
    >
      <div
        style={{
          backgroundColor: 'var(--bg-surface)',
          borderColor: isError ? 'rgba(244, 63, 94, 0.35)' : 'var(--border-main)'
        }}
        className={`rounded-2xl border flex items-center justify-center shadow-sm ${
          compact ? 'w-10 h-10' : 'w-12 h-12'
        }`}
      >
        {isError ? (
          <AlertTriangle size={compact ? 18 : 22} className="text-rose-400" />
        ) : (
          <Loader2 size={compact ? 18 : 22} className="text-blue-400 animate-spin" />
        )}
      </div>

      <div className="space-y-1 max-w-sm">
        <div
          style={{ color: 'var(--text-primary)' }}
          className={compact ? 'text-xs font-semibold' : 'text-sm font-semibold'}
        >
          {heading}
        </div>
        <div
          style={{ color: 'var(--text-muted)' }}
          className={compact ? 'text-[11px] leading-relaxed' : 'text-xs leading-relaxed'}
        >
          {subtitle}
        </div>
      </div>

      {isError && onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className={`mt-1 inline-flex items-center gap-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white font-medium transition-colors shadow ${
            compact ? 'px-3 py-1.5 text-[11px]' : 'px-4 py-2 text-xs'
          }`}
        >
          <RefreshCw size={compact ? 12 : 13} />
          <span>{retryLabel}</span>
        </button>
      )}
    </div>
  );
}
