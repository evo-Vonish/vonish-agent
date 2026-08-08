import { useMemo, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { PrismLight as SyntaxHighlighter } from 'react-syntax-highlighter';
import bash from 'react-syntax-highlighter/dist/esm/languages/prism/bash';
import css from 'react-syntax-highlighter/dist/esm/languages/prism/css';
import javascript from 'react-syntax-highlighter/dist/esm/languages/prism/javascript';
import json from 'react-syntax-highlighter/dist/esm/languages/prism/json';
import jsx from 'react-syntax-highlighter/dist/esm/languages/prism/jsx';
import markdown from 'react-syntax-highlighter/dist/esm/languages/prism/markdown';
import markup from 'react-syntax-highlighter/dist/esm/languages/prism/markup';
import powershell from 'react-syntax-highlighter/dist/esm/languages/prism/powershell';
import python from 'react-syntax-highlighter/dist/esm/languages/prism/python';
import tsx from 'react-syntax-highlighter/dist/esm/languages/prism/tsx';
import typescript from 'react-syntax-highlighter/dist/esm/languages/prism/typescript';
import yaml from 'react-syntax-highlighter/dist/esm/languages/prism/yaml';
import { vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism';
import { cn, copyToClipboard } from '@/lib/utils';

interface CodeBlockProps {
  code: string;
  language?: string;
}

interface DiffRow {
  kind: 'meta' | 'hunk' | 'add' | 'delete' | 'context';
  oldLine?: number;
  newLine?: number;
  text: string;
}

const languageAliases: Record<string, string> = {
  bash: 'shell',
  sh: 'shell',
  shell: 'shell',
  powershell: 'powershell',
  ps1: 'powershell',
  py: 'python',
  js: 'javascript',
  jsx: 'jsx',
  ts: 'typescript',
  tsx: 'tsx',
  md: 'markdown',
  yml: 'yaml',
};

SyntaxHighlighter.registerLanguage('bash', bash);
SyntaxHighlighter.registerLanguage('shell', bash);
SyntaxHighlighter.registerLanguage('css', css);
SyntaxHighlighter.registerLanguage('html', markup);
SyntaxHighlighter.registerLanguage('markup', markup);
SyntaxHighlighter.registerLanguage('javascript', javascript);
SyntaxHighlighter.registerLanguage('json', json);
SyntaxHighlighter.registerLanguage('jsx', jsx);
SyntaxHighlighter.registerLanguage('markdown', markdown);
SyntaxHighlighter.registerLanguage('powershell', powershell);
SyntaxHighlighter.registerLanguage('python', python);
SyntaxHighlighter.registerLanguage('tsx', tsx);
SyntaxHighlighter.registerLanguage('typescript', typescript);
SyntaxHighlighter.registerLanguage('yaml', yaml);

function normalizeLanguage(language?: string) {
  const value = (language || '').trim().toLowerCase();
  return languageAliases[value] ?? value;
}

function isDiffLike(language: string, code: string) {
  if (['diff', 'patch'].includes(language)) return true;
  return /(^|\n)(diff --git|@@ -\d+|\+\+\+ |--- )/.test(code);
}

function parseHunkHeader(line: string) {
  const match = /@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
  if (!match) return null;
  return { oldLine: Number(match[1]), newLine: Number(match[2]) };
}

function parseDiff(code: string): DiffRow[] {
  let oldLine = 0;
  let newLine = 0;
  return code.replace(/\n$/, '').split('\n').map((line) => {
    const hunk = parseHunkHeader(line);
    if (hunk) {
      oldLine = hunk.oldLine;
      newLine = hunk.newLine;
      return { kind: 'hunk', text: line };
    }
    if (line.startsWith('diff --git') || line.startsWith('index ') || line.startsWith('--- ') || line.startsWith('+++ ')) {
      return { kind: 'meta', text: line };
    }
    if (line.startsWith('+')) {
      return { kind: 'add', newLine: newLine++, text: line };
    }
    if (line.startsWith('-')) {
      return { kind: 'delete', oldLine: oldLine++, text: line };
    }
    const row = { kind: 'context' as const, oldLine: oldLine || undefined, newLine: newLine || undefined, text: line };
    if (oldLine) oldLine += 1;
    if (newLine) newLine += 1;
    return row;
  });
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void copyToClipboard(text).then((ok) => {
          if (!ok) return;
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1100);
        });
      }}
      className="rounded-md p-1.5 text-[#858585] transition-colors hover:bg-white/[0.075] hover:text-[#d4d4d4]"
      title={copied ? '已复制' : '复制代码'}
    >
      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
    </button>
  );
}

export function DiffViewer({ code }: { code: string }) {
  const rows = useMemo(() => parseDiff(code), [code]);
  const additions = rows.filter((row) => row.kind === 'add').length;
  const deletions = rows.filter((row) => row.kind === 'delete').length;
  const firstFile = rows.find((row) => row.text.startsWith('diff --git'))?.text
    .replace(/^diff --git a\//, '')
    .replace(/ b\/.*$/, '');

  return (
    <figure className="va-code-block va-diff-block">
      <figcaption className="va-code-header">
        <span className="min-w-0 truncate font-mono-code">{firstFile || 'diff'}</span>
        <span className="ml-auto font-mono-code text-[11px]">
          <span className="text-[#56F28C]">+{additions}</span>
          <span className="mx-1 text-[#5f5f5f]">/</span>
          <span className="text-[#f85149]">-{deletions}</span>
        </span>
        <CopyButton text={code} />
      </figcaption>
      <div className="va-diff-scroll">
        {rows.map((row, index) => (
          <div key={`${index}-${row.text}`} className={cn('va-diff-row', `is-${row.kind}`)}>
            <span className="va-diff-gutter">
              <span>{row.oldLine ?? ''}</span>
              <span>{row.newLine ?? ''}</span>
            </span>
            <span className="va-diff-mark">{row.kind === 'add' ? '+' : row.kind === 'delete' ? '-' : row.kind === 'hunk' ? '@' : ''}</span>
            <code className="va-diff-code">{row.text}</code>
          </div>
        ))}
      </div>
    </figure>
  );
}

export function CodeBlock({ code, language }: CodeBlockProps) {
  const lang = normalizeLanguage(language);
  if (isDiffLike(lang, code)) return <DiffViewer code={code} />;

  return (
    <figure className="va-code-block">
      <figcaption className="va-code-header">
        <span className="font-mono-code">{lang || 'text'}</span>
        <CopyButton text={code} />
      </figcaption>
      <SyntaxHighlighter
        language={lang || 'text'}
        style={vscDarkPlus}
        PreTag="div"
        customStyle={{
          margin: 0,
          padding: '14px 16px',
          background: 'transparent',
          fontSize: 12.5,
          lineHeight: 1.58,
        }}
        codeTagProps={{
          style: {
            fontFamily: 'var(--font-mono)',
            fontFeatureSettings: "'liga', 'calt'",
          },
        }}
        wrapLongLines={false}
      >
        {code.replace(/\n$/, '')}
      </SyntaxHighlighter>
    </figure>
  );
}
