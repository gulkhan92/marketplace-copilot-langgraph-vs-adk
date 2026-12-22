import type { ComponentProps } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/** Only these link targets are followed. Anything else (javascript:, data:, relative paths) is shown as plain text. */
const SAFE_LINK = /^(https?:\/\/|mailto:)/i;
export const isSafeLink = (href: string | undefined): href is string => !!href && SAFE_LINK.test(href.trim());

const components: Components = {
  a({ href, children }) {
    if (!isSafeLink(href)) return <span>{children}</span>;
    return (
      <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="font-medium text-accent underline underline-offset-2">
        {children}
      </a>
    );
  },
  // Images would load from a third-party address as soon as an answer is shown (tracking, leaks), so only the alt text is kept.
  img({ alt }) {
    return alt ? <span className="italic text-muted-foreground">[image: {alt}]</span> : null;
  },
  table({ children }) {
    return (
      <div className="my-3 overflow-x-auto rounded-md border border-border" tabIndex={0} role="region" aria-label="Table in the answer">
        <table className="w-full border-collapse text-left text-sm">{children}</table>
      </div>
    );
  },
  th: ({ children }) => <th scope="col" className="bg-muted px-3 py-2 font-semibold">{children}</th>,
  td: ({ children }) => <td className="num border-t border-border px-3 py-2 align-top">{children}</td>,
  h1: ({ children }) => <h3 className="mt-4 text-h4">{children}</h3>,
  h2: ({ children }) => <h3 className="mt-4 text-h4">{children}</h3>,
  h3: ({ children }) => <h4 className="mt-3 font-semibold">{children}</h4>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-6">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-6">{children}</ol>,
  p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
  code: ({ children }) => <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{children}</code>,
  pre: ({ children }) => <pre className="my-2 overflow-x-auto rounded-md bg-muted p-3 font-mono text-sm">{children}</pre>,
};

/**
 * Renders the markdown of an answer. Raw HTML in the text is never interpreted (no rehype-raw), links
 * and images are restricted, and headings start at level 3 so they nest under the turn heading.
 */
export function Markdown({ children, ...props }: { children: string } & Omit<ComponentProps<"div">, "children">) {
  return (
    <div {...props}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components} skipHtml={false} urlTransform={(url) => (isSafeLink(url) ? url : "")}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
