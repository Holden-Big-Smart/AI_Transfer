// src/pages/RPAWorkbench/components/ClarificationFormCard.tsx
import { useState } from 'react';
import { Check, CheckCircle2, ClipboardCheck, Edit3, Send, Sparkles } from 'lucide-react';
import type { RpaClarificationForm } from '../../../types/rpa';

interface ClarificationFormCardProps {
  messageId: string;
  form: RpaClarificationForm;
  disabled?: boolean;
  onSubmit: (formattedAnswer: string) => void | Promise<void>;
}

const SUBMITTED_STORAGE_PREFIX = 'rpa_clarification_submitted_';

function readSubmittedFlag(messageId: string): boolean {
  try {
    return localStorage.getItem(`${SUBMITTED_STORAGE_PREFIX}${messageId}`) === '1';
  } catch {
    return false;
  }
}

function writeSubmittedFlag(messageId: string, val: boolean): void {
  try {
    if (val) {
      localStorage.setItem(`${SUBMITTED_STORAGE_PREFIX}${messageId}`, '1');
    } else {
      localStorage.removeItem(`${SUBMITTED_STORAGE_PREFIX}${messageId}`);
    }
  } catch {
    // ignore storage errors
  }
}

export default function ClarificationFormCard({
  messageId,
  form,
  disabled = false,
  onSubmit,
}: ClarificationFormCardProps) {
  const [singleAnswers, setSingleAnswers] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const item of form.items) {
      if (item.type === 'single' && item.options && item.options.length > 0) {
        const rec = item.options.find((o) => o.recommended);
        if (rec) init[item.id] = rec.value;
      }
    }
    return init;
  });
  const [multiAnswers, setMultiAnswers] = useState<Record<string, string[]>>(() => {
    const init: Record<string, string[]> = {};
    for (const item of form.items) {
      if (item.type === 'multi' && item.options) {
        const recs = item.options.filter((o) => o.recommended).map((o) => o.value);
        if (recs.length > 0) init[item.id] = recs;
      }
    }
    return init;
  });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [submitted, setSubmitted] = useState<boolean>(() => readSubmittedFlag(messageId));
  const [collapsed, setCollapsed] = useState<boolean>(() => readSubmittedFlag(messageId));

  const answeredCount = form.items.filter((item) => {
    const noteVal = (notes[item.id] || '').trim();
    if (item.type === 'single') return Boolean(singleAnswers[item.id] || noteVal);
    if (item.type === 'multi') return (multiAnswers[item.id]?.length || 0) > 0 || Boolean(noteVal);
    return Boolean(noteVal);
  }).length;

  const handleAdoptAllRecommended = () => {
    const nextSingle: Record<string, string> = { ...singleAnswers };
    const nextMulti: Record<string, string[]> = { ...multiAnswers };
    for (const item of form.items) {
      if (!item.options || item.options.length === 0) continue;
      if (item.type === 'single') {
        const rec = item.options.find((o) => o.recommended) || item.options[0];
        if (rec) nextSingle[item.id] = rec.value;
      } else if (item.type === 'multi') {
        const recs = item.options.filter((o) => o.recommended).map((o) => o.value);
        if (recs.length > 0) nextMulti[item.id] = recs;
      }
    }
    setSingleAnswers(nextSingle);
    setMultiAnswers(nextMulti);
  };

  const handleToggleMulti = (itemId: string, val: string) => {
    setMultiAnswers((prev) => {
      const cur = prev[itemId] || [];
      const next = cur.includes(val) ? cur.filter((x) => x !== val) : [...cur, val];
      return { ...prev, [itemId]: next };
    });
  };

  const handleSubmit = async () => {
    if (disabled) return;
    const lines: string[] = [`### 需求确认清单回复（${form.title || '待确认事项'}）`, ''];
    for (const item of form.items) {
      const noteTxt = (notes[item.id] || '').trim();
      let choiceTxt = '';
      if (item.type === 'single') {
        const selVal = singleAnswers[item.id];
        if (selVal) {
          const matched = item.options?.find((o) => o.value === selVal);
          choiceTxt = matched ? `${matched.label} (${matched.value})` : selVal;
        }
      } else if (item.type === 'multi') {
        const selVals = multiAnswers[item.id] || [];
        if (selVals.length > 0) {
          choiceTxt = selVals
            .map((v) => {
              const matched = item.options?.find((o) => o.value === v);
              return matched ? `${matched.label} (${matched.value})` : v;
            })
            .join('、');
        }
      }
      const parts: string[] = [];
      if (choiceTxt) parts.push(`选择：**${choiceTxt}**`);
      if (noteTxt) parts.push(`补充：${noteTxt}`);
      if (parts.length === 0) parts.push('（按默认/待补充）');
      lines.push(`- **${item.id}. ${item.question}**：${parts.join(' ｜ ')}`);
    }

    writeSubmittedFlag(messageId, true);
    setSubmitted(true);
    setCollapsed(true);
    await onSubmit(lines.join('\n'));
  };

  if (submitted && collapsed) {
    return (
      <div className="mt-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 flex items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-1.5 text-emerald-400 font-medium min-w-0">
          <CheckCircle2 size={13} className="shrink-0" />
          <span className="truncate">
            已提交需求确认表单（{answeredCount}/{form.items.length} 项）
          </span>
        </div>
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] hover:border-blue-500 shrink-0"
        >
          <Edit3 size={10} />
          <span>查看 / 重填</span>
        </button>
      </div>
    );
  }

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-surface-alt)',
        borderColor: 'var(--border-main)',
      }}
      className="mt-2.5 rounded-xl border p-3 space-y-2.5 text-xs"
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5 font-semibold text-blue-400 min-w-0">
          <ClipboardCheck size={14} className="shrink-0" />
          <span className="truncate">{form.title || '待确认需求清单'}</span>
          <span
            style={{ backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }}
            className="px-1.5 py-0.5 rounded font-mono text-[10px]"
          >
            {answeredCount}/{form.items.length}
          </span>
        </div>
        <button
          type="button"
          disabled={disabled}
          onClick={handleAdoptAllRecommended}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-blue-500/15 border border-blue-500/35 text-blue-400 hover:bg-blue-500/25 text-[10px] font-medium disabled:opacity-45"
        >
          <Sparkles size={10} />
          <span>一键采纳推荐</span>
        </button>
      </div>

      {form.description && (
        <p style={{ color: 'var(--text-muted)' }} className="text-[11px] leading-snug">
          {form.description}
        </p>
      )}

      <div className="space-y-2.5">
        {form.items.map((item) => {
          const singleVal = singleAnswers[item.id] || '';
          const multiVals = multiAnswers[item.id] || [];
          return (
            <div
              key={item.id}
              style={{
                backgroundColor: 'var(--bg-input)',
                borderColor: 'var(--border-subtle)',
              }}
              className="rounded-lg border p-2.5 space-y-2"
            >
              <div className="flex items-start gap-1.5 text-[11.5px] font-medium leading-snug">
                <span className="px-1.5 py-0.2 rounded bg-blue-500/15 text-blue-400 font-mono text-[10px] shrink-0 mt-0.5">
                  {item.id}
                </span>
                <span style={{ color: 'var(--text-primary)' }} className="flex-1">
                  {item.question}
                </span>
                <span
                  style={{ color: 'var(--text-subtle)' }}
                  className="text-[9.5px] shrink-0"
                >
                  {item.type === 'multi' ? '多选' : item.type === 'text' ? '填空' : '单选'}
                </span>
              </div>

              {item.options && item.options.length > 0 && item.type !== 'text' && (
                <div className="flex flex-wrap gap-1.5">
                  {item.options.map((opt) => {
                    const selected =
                      item.type === 'multi'
                        ? multiVals.includes(opt.value)
                        : singleVal === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        disabled={disabled}
                        onClick={() => {
                          if (item.type === 'multi') {
                            handleToggleMulti(item.id, opt.value);
                          } else {
                            setSingleAnswers((prev) => ({
                              ...prev,
                              [item.id]: prev[item.id] === opt.value ? '' : opt.value,
                            }));
                          }
                        }}
                        style={
                          selected
                            ? undefined
                            : {
                                backgroundColor: 'var(--bg-surface)',
                                borderColor: 'var(--border-main)',
                                color: 'var(--text-secondary)',
                              }
                        }
                        className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-[11px] text-left transition-colors disabled:opacity-50 ${
                          selected
                            ? 'bg-blue-600/22 border-blue-500 text-blue-400 font-medium'
                            : 'hover:border-blue-500/50'
                        }`}
                      >
                        {selected && <Check size={11} className="shrink-0" />}
                        <span>{opt.label}</span>
                        {opt.recommended && (
                          <span className="px-1 py-0.2 rounded bg-emerald-500/18 text-emerald-400 text-[9px] font-semibold">
                            推荐
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}

              <input
                type="text"
                disabled={disabled}
                value={notes[item.id] || ''}
                onChange={(e) =>
                  setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))
                }
                placeholder={item.note_placeholder || '可选：补充选项之外的额外说明...'}
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-subtle)',
                  color: 'var(--text-primary)',
                }}
                className="w-full rounded-md border px-2 py-1 text-[11px] focus:outline-none focus:border-blue-500"
              />
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-end gap-2 pt-0.5">
        {submitted && (
          <button
            type="button"
            onClick={() => setCollapsed(true)}
            style={{ color: 'var(--text-muted)' }}
            className="px-2.5 py-1 rounded-lg text-[11px] hover:underline"
          >
            收起
          </button>
        )}
        <button
          type="button"
          disabled={disabled}
          onClick={() => void handleSubmit()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 text-white text-[11px] font-medium shadow-xs"
        >
          <Send size={11} />
          <span>{submitted ? '重新提交确认' : '确认并提交给 AI'}</span>
        </button>
      </div>
    </div>
  );
}
