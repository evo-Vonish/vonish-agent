import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { cn } from '@/lib/utils';
import { CodeBlock } from './CodeBlock';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import 'katex/dist/katex.min.css';

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

export function MarkdownRenderer({ content, className }: MarkdownRendererProps) {
  return (
    <ReactMarkdown
      className={cn(
        'markdown-body prose prose-invert prose-sm max-w-none',
        'text-foreground leading-relaxed',
        className,
      )}
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={[rehypeKatex]}
      components={{
        code({ inline, className: codeClassName, children, ...props }: any) {
          const match = /language-([\w-]+)/.exec(codeClassName || '');
          const code = String(children ?? '');
          if (inline) {
            return (
              <code className="inline-code" {...props}>
                {children}
              </code>
            );
          }
          return <CodeBlock language={match?.[1]} code={code} />;
        },
        a({ children, href, ...props }) {
          const isExternal = typeof href === 'string' && /^https?:\/\//i.test(href);
          return (
            <a
              {...props}
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(event) => {
                // Modifier / non-left clicks keep native behaviour (open in new tab, etc.).
                if (
                  !isExternal ||
                  event.metaKey ||
                  event.ctrlKey ||
                  event.shiftKey ||
                  event.altKey ||
                  event.button !== 0
                ) {
                  return;
                }
                // Plain click → open the in-app reader panel instead of navigating away.
                event.preventDefault();
                useWorkbenchStore.getState().openReaderTab(href as string);
              }}
            >
              {children}
            </a>
          );
        },
      }}
    >
      {content}
    </ReactMarkdown>
  );
}
