import ReactMarkdown from 'react-markdown';
import { Children, isValidElement } from 'react';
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
        pre({ children }: any) {
          const child = Children.toArray(children)[0];
          if (!isValidElement(child)) return <pre>{children}</pre>;
          const childProps = child.props as { className?: string; children?: unknown };
          const match = /language-([\w-]+)/.exec(childProps.className || '');
          return <CodeBlock language={match?.[1]} code={String(childProps.children ?? '')} />;
        },
        code({ node: _node, className: codeClassName, children, ...props }: any) {
          return (
            <code className={cn('inline-code', codeClassName)} {...props}>
              {children}
            </code>
          );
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
