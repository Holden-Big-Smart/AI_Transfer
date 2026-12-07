// src/pages/RPAWorkbench/components/MarkdownMessage.tsx
import { useState, type ReactNode } from 'react';
import { Check, Copy } from 'lucide-react';

interface MarkdownMessageProps {
  content: string;
}

type BlockNode =
  | { type: 'code'; lang: string; code: string; closed: boolean }
  | { type: 'heading'; level: number; text: string }
  | { type: 'hr' }
  | { type: 'blockquote'; lines: string[] }
  | { type: 'table'; headers: string[]; alignments: Array<'left' | 'center' | 'right'>; rows: string[][] }
  | { type: 'list'; ordered: boolean; items: Array<{ text: string; children: string[] }> }
  | { type: 'paragraph'; lines: string[] };

function isSafeUrl(url: string): boolean {
  const trimmed = url.trim().toLowerCase();
  return (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('mailto:')
  );
}

function splitTableCells(line: string): string[] {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  const cells: string[] = [];
  let cur = '';
  for (let i = 0; i < s.length; i += 1) {
    if (s[i] === '\\' && i + 1 < s.length && s[i + 1] === '|') {
      cur += '|';
      i += 1;
    } else if (s[i] === '|') {
      cells.push(cur.trim());
      cur = '';
    } else {
      cur += s[i];
    }
  }
  cells.push(cur.trim());
  return cells;
}

function parseTableSeparator(line: string): Array<'left' | 'center' | 'right'> | null {
  const trimmed = line.trim();
  if (!trimmed.includes('|') || !trimmed.includes('-')) return null;
  const cells = splitTableCells(trimmed);
  if (cells.length === 0) return null;
  const aligns: Array<'left' | 'center' | 'right'> = [];
  for (const c of cells) {
    if (!/^:?-{3,}:?$/.test(c)) return null;
    if (c.startsWith(':') && c.endsWith(':')) aligns.push('center');
    else if (c.endsWith(':')) aligns.push('right');
    else aligns.push('left');
  }
  return aligns;
}

function isBlockStarter(line: string, nextLine?: string): boolean {
  const trimmed = line.trim();
  if (!trimmed) return true;
  if (/^```/.test(trimmed)) return true;
  if (/^#{1,6}\s+/.test(trimmed)) return true;
  if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) return true;
  if (/^>\s?/.test(trimmed)) return true;
  if (/^[-*+]\s+/.test(trimmed)) return true;
  if (/^\d+\.\s+/.test(trimmed)) return true;
  if (trimmed.includes('|') && nextLine && parseTableSeparator(nextLine) !== null) return true;
  return false;
}

function parseMarkdownBlocks(raw: string): BlockNode[] {
  const normalized = (raw || '').replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');
  const blocks: BlockNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // 1. 围栏代码块（支持流式未闭合代码块）
    const fenceMatch = trimmed.match(/^```([A-Za-z0-9_+-]*)/);
    if (fenceMatch) {
      const lang = fenceMatch[1] || '';
      const codeLines: string[] = [];
      let closed = false;
      i += 1;
      while (i < lines.length) {
        if (/^```\s*$/.test(lines[i].trim())) {
          closed = true;
          i += 1;
          break;
        }
        codeLines.push(lines[i]);
        i += 1;
      }
      blocks.push({ type: 'code', lang, code: codeLines.join('\n'), closed });
      continue;
    }

    // 2. 标题 # ~ ######
    const headingMatch = trimmed.match(/^(#{1,6})\s+(.+)$/);
    if (headingMatch) {
      blocks.push({
        type: 'heading',
        level: headingMatch[1].length,
        text: headingMatch[2].replace(/\s+#+\s*$/, '').trim(),
      });
      i += 1;
      continue;
    }

    // 3. 分隔线
    if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: 'hr' });
      i += 1;
      continue;
    }

    // 4. GFM 表格
    if (trimmed.includes('|') && i + 1 < lines.length) {
      const alignments = parseTableSeparator(lines[i + 1]);
      if (alignments) {
        const headers = splitTableCells(trimmed);
        const rows: string[][] = [];
        i += 2;
        while (i < lines.length) {
          const rowTrim = lines[i].trim();
          if (!rowTrim || !rowTrim.includes('|')) break;
          rows.push(splitTableCells(rowTrim));
          i += 1;
        }
        blocks.push({ type: 'table', headers, alignments, rows });
        continue;
      }
    }

    // 5. 引用块
    if (/^>\s?/.test(trimmed)) {
      const qLines: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
        qLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push({ type: 'blockquote', lines: qLines });
      continue;
    }

    // 6. 有序 / 无序列表（支持缩进子项）
    const ulMatch = line.match(/^(\s*)[-*+]\s+(.*)$/);
    const olMatch = line.match(/^(\s*)\d+\.\s+(.*)$/);
    if (ulMatch || olMatch) {
      const ordered = Boolean(olMatch);
      const items: Array<{ text: string; children: string[] }> = [];
      while (i < lines.length) {
        const cur = lines[i];
        const mUl = cur.match(/^(\s*)[-*+]\s+(.*)$/);
        const mOl = cur.match(/^(\s*)\d+\.\s+(.*)$/);
        const m = mUl || mOl;
        if (!m) break;
        const indent = m[1].length;
        if (indent >= 2 && items.length > 0) {
          items[items.length - 1].children.push(m[2].trim());
          i += 1;
          continue;
        }
        if ((ordered && !mOl) || (!ordered && !mUl)) {
          break;
        }
        items.push({ text: m[2].trim(), children: [] });
        i += 1;
      }
      blocks.push({ type: 'list', ordered, items });
      continue;
    }

    // 7. 普通段落
    const pLines: string[] = [line];
    i += 1;
    while (i < lines.length && !isBlockStarter(lines[i], lines[i + 1])) {
      pLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ type: 'paragraph', lines: pLines });
  }

  return blocks;
}

const INLINE_TOKEN_RE =
  /(`[^`\n]+`|\[[^\]\n]+\]\([^)\s]+\)|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|~~[^~\n]+?~~|\*[^*\n]+?\*)/g;

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  const re = new RegExp(INLINE_TOKEN_RE.source, 'g');
  let tokenIdx = 0;

  while ((match = re.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push(text.slice(lastIdx, match.index));
    }
    const token = match[0];
    const k = `${keyPrefix}_${tokenIdx}`;
    tokenIdx += 1;

    if (token.startsWith('`') && token.endsWith('`') && token.length >= 2) {
      parts.push(
        <code
          key={k}
          style={{
            backgroundColor: 'var(--bg-code)',
            borderColor: 'var(--border-subtle)',
            color: 'var(--tok-func)',
          }}
          className="px-1.5 py-0.5 mx-0.5 rounded border font-mono text-[11px] break-all"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith('[')) {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch && isSafeUrl(linkMatch[2])) {
        parts.push(
          <a
            key={k}
            href={linkMatch[2]}
            target="_blank"
            rel="noopener noreferrer"
            className="text-blue-400 underline underline-offset-2 hover:opacity-80 break-all"
          >
            {renderInline(linkMatch[1], `${k}_a`)}
          </a>
        );
      } else {
        parts.push(token);
      }
    } else if (token.startsWith('***') && token.endsWith('***') && token.length > 6) {
      parts.push(
        <strong key={k} className="font-semibold italic">
          {renderInline(token.slice(3, -3), `${k}_bi`)}
        </strong>
      );
    } else if (token.startsWith('**') && token.endsWith('**') && token.length > 4) {
      parts.push(
        <strong key={k} style={{ color: 'var(--text-primary)' }} className="font-semibold">
          {renderInline(token.slice(2, -2), `${k}_b`)}
        </strong>
      );
    } else if (token.startsWith('~~') && token.endsWith('~~') && token.length > 4) {
      parts.push(
        <del key={k} className="line-through opacity-75">
          {renderInline(token.slice(2, -2), `${k}_del`)}
        </del>
      );
    } else if (token.startsWith('*') && token.endsWith('*') && token.length > 2) {
      parts.push(
        <em key={k} className="italic">
          {renderInline(token.slice(1, -1), `${k}_i`)}
        </em>
      );
    } else {
      parts.push(token);
    }

    lastIdx = re.lastIndex;
  }

  if (lastIdx < text.length) {
    parts.push(text.slice(lastIdx));
  }
  return parts;
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard denial
    }
  };

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-code)',
        borderColor: 'var(--border-main)',
      }}
      className="my-2 rounded-xl border overflow-hidden"
    >
      <div
        style={{
          backgroundColor: 'var(--bg-surface-alt)',
          borderColor: 'var(--border-subtle)',
          color: 'var(--text-muted)',
        }}
        className="px-2.5 py-1 border-b flex items-center justify-between text-[10px] font-mono"
      >
        <span>{lang || 'text'}</span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded hover:bg-blue-500/15 hover:text-blue-400 transition-colors"
          title="复制代码"
        >
          {copied ? <Check size={11} className="text-emerald-400" /> : <Copy size={11} />}
          <span>{copied ? '已复制' : '复制'}</span>
        </button>
      </div>
      <pre
        style={{ color: 'var(--code-text)' }}
        className="p-2.5 text-[11px] font-mono leading-relaxed overflow-x-auto whitespace-pre"
      >
        <code>{code}</code>
      </pre>
    </div>
  );
}

export default function MarkdownMessage({ content }: MarkdownMessageProps) {
  const blocks = parseMarkdownBlocks(content);

  return (
    <div
      style={{ color: 'var(--text-primary)' }}
      className="min-w-0 max-w-full space-y-2 text-xs leading-relaxed break-words"
    >
      {blocks.map((block, idx) => {
        if (block.type === 'code') {
          return <CodeBlock key={`b_${idx}`} lang={block.lang} code={block.code} />;
        }

        if (block.type === 'heading') {
          const sizeCls =
            block.level === 1
              ? 'text-sm font-bold pt-1 pb-1 border-b'
              : block.level === 2
              ? 'text-[13px] font-bold pt-1 pb-0.5 border-b'
              : block.level === 3
              ? 'text-xs font-bold pt-1'
              : 'text-xs font-semibold pt-0.5';
          return (
            <div
              key={`b_${idx}`}
              style={
                block.level <= 2
                  ? { borderColor: 'var(--border-subtle)', color: 'var(--text-primary)' }
                  : { color: 'var(--text-primary)' }
              }
              className={sizeCls}
            >
              {renderInline(block.text, `h_${idx}`)}
            </div>
          );
        }

        if (block.type === 'hr') {
          return (
            <hr
              key={`b_${idx}`}
              style={{ borderColor: 'var(--border-main)' }}
              className="my-2 border-t"
            />
          );
        }

        if (block.type === 'blockquote') {
          return (
            <blockquote
              key={`b_${idx}`}
              style={{
                backgroundColor: 'var(--bg-surface-alt)',
                color: 'var(--text-secondary)',
              }}
              className="border-l-2 border-blue-500/70 pl-2.5 pr-2 py-1.5 rounded-r-lg space-y-1 text-[11.5px]"
            >
              {block.lines.map((ln, li) => (
                <div key={`bq_${idx}_${li}`}>{renderInline(ln, `bq_${idx}_${li}`)}</div>
              ))}
            </blockquote>
          );
        }

        if (block.type === 'table') {
          return (
            <div
              key={`b_${idx}`}
              style={{ borderColor: 'var(--border-main)' }}
              className="my-1.5 w-full max-w-full rounded-xl border overflow-x-auto"
            >
              <table className="w-full min-w-[420px] border-collapse text-[11px]">
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-surface-alt)' }}>
                    {block.headers.map((cell, ci) => (
                      <th
                        key={`th_${idx}_${ci}`}
                        style={{
                          borderColor: 'var(--border-subtle)',
                          color: 'var(--text-primary)',
                          textAlign: block.alignments[ci] || 'left',
                        }}
                        className="px-2.5 py-1.5 border-b font-semibold whitespace-nowrap"
                      >
                        {renderInline(cell, `th_${idx}_${ci}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, ri) => (
                    <tr
                      key={`tr_${idx}_${ri}`}
                      style={{ borderColor: 'var(--border-subtle)' }}
                      className="border-t last:border-b-0"
                    >
                      {block.headers.map((_, ci) => (
                        <td
                          key={`td_${idx}_${ri}_${ci}`}
                          style={{
                            color: 'var(--text-secondary)',
                            textAlign: block.alignments[ci] || 'left',
                          }}
                          className="px-2.5 py-1.5 align-top break-words leading-snug"
                        >
                          {renderInline(row[ci] || '', `td_${idx}_${ri}_${ci}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (block.type === 'list') {
          const ListTag = block.ordered ? 'ol' : 'ul';
          return (
            <ListTag
              key={`b_${idx}`}
              className={`${
                block.ordered ? 'list-decimal' : 'list-disc'
              } pl-4 space-y-1`}
            >
              {block.items.map((item, li) => (
                <li key={`li_${idx}_${li}`} className="leading-relaxed">
                  <span>{renderInline(item.text, `li_${idx}_${li}`)}</span>
                  {item.children.length > 0 && (
                    <ul className="list-circle pl-4 mt-1 space-y-0.5">
                      {item.children.map((sub, si) => (
                        <li key={`sub_${idx}_${li}_${si}`}>
                          {renderInline(sub, `sub_${idx}_${li}_${si}`)}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ListTag>
          );
        }

        return (
          <p key={`b_${idx}`} className="leading-relaxed">
            {block.lines.map((ln, li) => (
              <span key={`p_${idx}_${li}`}>
                {li > 0 && <br />}
                {renderInline(ln, `p_${idx}_${li}`)}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}
