/* eslint-disable react-refresh/only-export-components */
// src/components/notes/SyntaxHighlightEditor.tsx
import { useEffect, useMemo, useRef } from 'react';
import { Compartment, EditorState, type Extension } from '@codemirror/state';
import {
  EditorView,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  placeholder as cmPlaceholder
} from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import {
  HighlightStyle,
  StreamLanguage,
  bracketMatching,
  indentUnit,
  syntaxHighlighting
} from '@codemirror/language';
import { tags } from '@lezer/highlight';
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { sql } from '@codemirror/lang-sql';
import { json } from '@codemirror/lang-json';
import { shell } from '@codemirror/legacy-modes/mode/shell';

// 保留导出以兼容任何历史引用
export function highlightCodeToHtml(code: string): string {
  return (code || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function resolveLanguageExtension(lang?: string): Extension {
  const key = (lang || 'python').toLowerCase().trim();
  if (key === 'typescript' || key === 'ts' || key === 'tsx') {
    return javascript({ typescript: true, jsx: true });
  }
  if (key === 'javascript' || key === 'js' || key === 'jsx') {
    return javascript({ typescript: false, jsx: true });
  }
  if (key === 'sql') {
    return sql();
  }
  if (key === 'json') {
    return json();
  }
  if (key === 'bash' || key === 'sh' || key === 'shell') {
    return StreamLanguage.define(shell);
  }
  return python();
}

const themeHighlightStyle = HighlightStyle.define([
  { tag: [tags.string, tags.special(tags.string), tags.regexp], color: 'var(--tok-str)' },
  { tag: [tags.comment, tags.lineComment, tags.blockComment], color: 'var(--tok-comment)', fontStyle: 'italic' },
  { tag: [tags.meta, tags.annotation], color: 'var(--tok-decorator)' },
  {
    tag: [
      tags.keyword,
      tags.controlKeyword,
      tags.definitionKeyword,
      tags.moduleKeyword,
      tags.operatorKeyword,
      tags.bool,
      tags.null
    ],
    color: 'var(--tok-kw)',
    fontWeight: '600'
  },
  { tag: [tags.standard(tags.variableName), tags.typeName, tags.className], color: 'var(--tok-builtin)' },
  { tag: [tags.function(tags.variableName), tags.function(tags.propertyName)], color: 'var(--tok-func)' },
  { tag: [tags.number, tags.integer, tags.float], color: 'var(--tok-num)' },
  { tag: [tags.propertyName, tags.attributeName], color: 'var(--tok-func)' }
]);

const baseEditorTheme = EditorView.theme({
  '&': {
    backgroundColor: 'var(--bg-code)',
    color: 'var(--code-text)',
    fontSize: '12px',
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
    width: '100%'
  },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: 'inherit',
    lineHeight: '1.6'
  },
  '.cm-content': {
    padding: '12px 14px',
    caretColor: 'var(--code-caret)'
  },
  '.cm-line': {
    padding: '0 2px'
  },
  '.cm-gutters': {
    backgroundColor: 'var(--bg-code-gutter)',
    color: 'var(--text-subtle)',
    borderRight: '1px solid var(--border-subtle)',
    userSelect: 'none'
  },
  '.cm-lineNumbers .cm-gutterElement': {
    padding: '0 10px 0 12px',
    minWidth: '40px'
  },
  '.cm-activeLine': {
    backgroundColor: 'rgba(59, 130, 246, 0.08)'
  },
  '.cm-activeLineGutter': {
    backgroundColor: 'rgba(59, 130, 246, 0.14)',
    color: 'var(--text-secondary)'
  },
  '.cm-cursor, .cm-dropCursor': {
    borderLeftColor: 'var(--code-caret)',
    borderLeftWidth: '1.5px'
  },
  '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection': {
    backgroundColor: 'rgba(59, 130, 246, 0.34) !important'
  },
  '.cm-placeholder': {
    color: 'var(--code-placeholder)'
  },
  '&.cm-focused': {
    outline: 'none'
  }
});

export interface HighlightEditorProps {
  value: string;
  onChange: (val: string) => void;
  language?: string;
  placeholder?: string;
  minHeightClass?: string;
  autoHeight?: boolean;
  wordWrap?: boolean;
  readOnly?: boolean;
}

export function SyntaxHighlightEditor({
  value,
  onChange,
  language = 'python',
  placeholder = '# 在此输入或粘贴代码...',
  minHeightClass = 'h-full',
  autoHeight = false,
  wordWrap = false,
  readOnly = false
}: HighlightEditorProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<EditorView | null>(null);
  const onChangeRef = useRef(onChange);
  const applyingExternalRef = useRef(false);

  const langComp = useMemo(() => new Compartment(), []);
  const wrapComp = useMemo(() => new Compartment(), []);
  const readOnlyComp = useMemo(() => new Compartment(), []);
  const placeholderComp = useMemo(() => new Compartment(), []);
  const layoutComp = useMemo(() => new Compartment(), []);

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  const buildLayoutTheme = (isAutoHeight: boolean) =>
    EditorView.theme(
      isAutoHeight
        ? {
            '&': { maxHeight: '560px', minHeight: '130px' },
            '.cm-scroller': { maxHeight: '560px', minHeight: '130px' },
            '.cm-content': { minHeight: '106px' }
          }
        : {
            '&': { height: '100%' },
            '.cm-scroller': { height: '100%' }
          }
    );

  // 初始化 CodeMirror 6 实例
  useEffect(() => {
    const parent = hostRef.current;
    if (!parent) return;

    const state = EditorState.create({
      doc: value || '',
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        history(),
        drawSelection(),
        bracketMatching(),
        indentUnit.of('    '),
        keymap.of([indentWithTab, ...defaultKeymap, ...historyKeymap]),
        syntaxHighlighting(themeHighlightStyle),
        baseEditorTheme,
        layoutComp.of(buildLayoutTheme(autoHeight)),
        langComp.of(resolveLanguageExtension(language)),
        wrapComp.of(wordWrap ? EditorView.lineWrapping : []),
        readOnlyComp.of([
          EditorState.readOnly.of(readOnly),
          EditorView.editable.of(!readOnly)
        ]),
        placeholderComp.of(cmPlaceholder(placeholder)),
        EditorView.updateListener.of((update) => {
          if (update.docChanged && !applyingExternalRef.current) {
            onChangeRef.current(update.state.doc.toString());
          }
        })
      ]
    });

    const view = new EditorView({ state, parent });
    viewRef.current = view;

    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 同步外部文档内容（切换页签或远端更新时无损同步，不打断本地编辑）
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    const next = value || '';
    if (next !== current) {
      applyingExternalRef.current = true;
      view.dispatch({
        changes: { from: 0, to: current.length, insert: next }
      });
      applyingExternalRef.current = false;
    }
  }, [value]);

  // 动态切换语法语言、自动换行、只读态、占位文案与高度模式
  useEffect(() => {
    viewRef.current?.dispatch({
      effects: langComp.reconfigure(resolveLanguageExtension(language))
    });
  }, [language, langComp]);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: wrapComp.reconfigure(wordWrap ? EditorView.lineWrapping : [])
    });
  }, [wordWrap, wrapComp]);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: readOnlyComp.reconfigure([
        EditorState.readOnly.of(readOnly),
        EditorView.editable.of(!readOnly)
      ])
    });
  }, [readOnly, readOnlyComp]);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: placeholderComp.reconfigure(cmPlaceholder(placeholder))
    });
  }, [placeholder, placeholderComp]);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: layoutComp.reconfigure(buildLayoutTheme(autoHeight))
    });
  }, [autoHeight, layoutComp]);

  return (
    <div
      className={`cm-code-wrapper relative w-full ${
        autoHeight ? '' : minHeightClass
      } bg-[#111318] border border-gray-800 rounded-xl overflow-hidden focus-within:border-blue-500/60 transition-colors`}
    >
      <div ref={hostRef} className={autoHeight ? 'w-full' : 'w-full h-full'} />
    </div>
  );
}
