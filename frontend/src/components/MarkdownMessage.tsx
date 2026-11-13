"use client";

import React, { memo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "@/lib/api";
import { sourceTypeMeta } from "@/lib/sourceType";

interface MarkdownMessageProps {
  content: string;
  citations?: Citation[];
}

const CITATION_RE = /\[(\d+)\]/g;

function linkifyCitations(text: string, citations: Citation[]): string {
  if (citations.length === 0) return text;
  return text.replace(CITATION_RE, (m, n) => {
    const c = citations[Number(n) - 1];
    return c?.url ? `[${n}](${c.url} "${c.source_name.replace(/"/g, "'")}")` : m;
  });
}

function CitationHover({ citation, children }: { citation: Citation; children: React.ReactNode }) {
  const [show, setShow] = useState(false);
  const meta = sourceTypeMeta(citation.source_type);

  return (
    <span
      className="relative inline"
      onMouseEnter={() => setShow(true)}
      onMouseLeave={() => setShow(false)}
    >
      {children}
      {show && (
        <span className="absolute bottom-full start-1/2 z-50 mb-1.5 w-64 -translate-x-1/2 rounded-lg border border-border bg-popover p-3 text-start shadow-lg">
          <span className="flex items-center gap-1.5">
            <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded ${meta.tint}`}>
              {meta.icon("h-3 w-3")}
            </span>
            <span className="truncate text-2sm font-medium text-foreground">{citation.source_name}</span>
          </span>
          {citation.snippet && (
            <span className="mt-1.5 block text-2xs leading-relaxed text-muted-foreground line-clamp-3">
              {citation.snippet}
            </span>
          )}
        </span>
      )}
    </span>
  );
}

const MarkdownMessageInner = memo(function MarkdownMessageInner({ content, citations = [] }: MarkdownMessageProps) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        // Answers can be steered by indexed content, so never load images
        // automatically: an image URL could carry data to an outside host.
        // Show a link the reader can choose to open instead.
        img: ({ src, alt }) =>
          typeof src === "string" && src ? (
            <a href={src} target="_blank" rel="noopener noreferrer nofollow" className="text-primary underline">
              {alt || "Image"} (external image)
            </a>
          ) : null,
        a: ({ href, title, children }) => {
          const isCitation = /^\d+$/.test(String(children));
          if (isCitation) {
            const idx = Number(String(children)) - 1;
            const citation = citations[idx];
            const link = (
              <a
                href={href}
                title={title}
                target="_blank"
                rel="noopener noreferrer"
                className="mx-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded bg-primary/10 px-1 align-text-top text-2xs font-semibold text-primary no-underline hover:bg-primary/20"
              >
                {children}
              </a>
            );
            if (citation) {
              return <CitationHover citation={citation}>{link}</CitationHover>;
            }
            return link;
          }
          return (
            <a href={href} title={title} target="_blank" rel="noopener noreferrer" className="text-primary underline decoration-primary/40 hover:decoration-primary">
              {children}
            </a>
          );
        },
        code: ({ className, children }) => {
          const block = /language-/.test(className || "");
          return block ? (
            <code className={className}>{children}</code>
          ) : (
            <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[0.85em] text-foreground">{children}</code>
          );
        },
        pre: ({ children }) => (
          <pre className="my-3 overflow-x-auto rounded-lg border border-border bg-secondary/60 p-3 font-mono text-2sm">{children}</pre>
        ),
        table: ({ children }) => (
          <div className="my-3 overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-2sm">{children}</table>
          </div>
        ),
        th: ({ children }) => <th className="border-b border-border bg-secondary/60 px-3 py-2 text-start font-semibold">{children}</th>,
        td: ({ children }) => <td className="border-b border-border/60 px-3 py-1.5 align-top">{children}</td>,
        ul: ({ children }) => <ul className="my-2 list-disc space-y-1 ps-5">{children}</ul>,
        ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 ps-5">{children}</ol>,
        p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
        h1: ({ children }) => <h3 className="mb-1.5 mt-3 text-base font-semibold first:mt-0">{children}</h3>,
        h2: ({ children }) => <h3 className="mb-1.5 mt-3 text-base font-semibold first:mt-0">{children}</h3>,
        h3: ({ children }) => <h4 className="mb-1 mt-3 text-sm font-semibold first:mt-0">{children}</h4>,
        strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
        blockquote: ({ children }) => <blockquote className="my-2 border-s-2 border-primary/40 ps-3 text-muted-foreground">{children}</blockquote>,
      }}
    >
      {linkifyCitations(content, citations)}
    </ReactMarkdown>
  );
});

export default function MarkdownMessage({ content, citations = [] }: MarkdownMessageProps) {
  return (
    <div className="prose-nexus text-sm leading-relaxed">
      <MarkdownMessageInner content={content} citations={citations} />
    </div>
  );
}
