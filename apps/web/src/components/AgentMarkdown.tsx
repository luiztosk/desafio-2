// Safe markdown for ASSISTANT text only (Plan 54 P1-1/P1-2, slice C).
//
// Sync responses only: POST /chat returns complete text, so this renders
// the finished string. There is deliberately no streaming parser and no
// partial-line repair machinery here — that machinery existed for an SSE
// transport this app does not have (no streaming/polling endpoint is
// invented by this slice).
//
// Safety: react-markdown renders an AST to React elements and never uses
// dangerouslySetInnerHTML; raw HTML in model text is dropped because
// rehype-raw is intentionally absent. The default urlTransform is kept
// (disallowed protocols such as javascript: are dropped). Links open in
// a new tab with rel="noopener noreferrer". User text never passes
// through this component — user bubbles stay plain React text children.

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export default function AgentMarkdown({ content }: { content: string }) {
  return (
    <div className="bubble-markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
          // Wide GFM tables scroll horizontally inside their own frame
          // (ACC-119): the frame carries overflow-x/min-width in
          // styles.css, so the table never widens the bubble, the
          // trace expansion, or the page. Props are preserved (the
          // react-markdown `node` extra is stripped before spreading).
          table: ({ node: _node, children, ...props }) => (
            <div className="markdown-table-wrap">
              <table {...props}>{children}</table>
            </div>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
