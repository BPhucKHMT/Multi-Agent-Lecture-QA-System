import { createContext, memo, useContext, useEffect, useMemo, useState } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import type { Nodes as MdNode, Root as MdRoot } from 'mdast';
import type { Handle } from 'mdast-util-from-markdown';
import type {} from 'remark-parse';
import type { Processor } from 'unified';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism';
import { Copy, Check, Terminal, AlertCircle, Code } from 'lucide-react';
import { buildCitationItems, buildCitationItemsFromContext } from '../../lib/utils/citation';
import { normalizeSourceUrl } from '../../lib/utils/sourceUrl';
import { stripDirectionalOverrides } from '../../lib/utils/visibleText';
import type { RagResponse } from '../../types/rag';

type MarkdownRendererProps = {
  content: string;
  response?: RagResponse;
  tempContext?: any[];
  className?: string;
  isStreaming?: boolean;
};

const CodeBlock = memo(function CodeBlock({ language, value }: { language: string; value: string }) {
  const [copyFeedback, setCopyFeedback] = useState<{
    phase: 'copying' | 'copied' | 'failed';
    value?: string;
  }>();
  const copying = copyFeedback?.phase === 'copying';
  if (copyFeedback?.value !== undefined && copyFeedback.value !== value) {
    setCopyFeedback(copying ? { phase: 'copying' } : undefined);
  }
  const copied = copyFeedback?.phase === 'copied';
  const copyFailed = copyFeedback?.phase === 'failed';

  useEffect(() => {
    if (copyFeedback?.phase !== 'copied') return;
    const timeout = window.setTimeout(() => setCopyFeedback(undefined), 2000);
    return () => window.clearTimeout(timeout);
  }, [copyFeedback]);

  const handleCopy = async () => {
    if (copying) return;

    const clipboard = navigator.clipboard;
    if (!clipboard?.writeText) {
      setCopyFeedback({ phase: 'failed', value });
      return;
    }

    setCopyFeedback({ phase: 'copying', value });
    let phase: 'copied' | 'failed' = 'copied';
    try {
      await clipboard.writeText(value);
    } catch {
      phase = 'failed';
    }
    setCopyFeedback((pending) => pending?.value === value ? { phase, value } : undefined);
  };

  const isOutput = language === 'output';
  const isError = language === 'error';
  const isTerminal = isOutput || isError;

  return (
    <div className={`not-prose group relative my-6 overflow-hidden rounded-2xl border shadow-lg transition-all duration-300 
      ${isOutput ? 'border-emerald-500/20 bg-[#0d1117] shadow-emerald-500/5' : 
        isError ? 'border-rose-500/20 bg-[#0d1117] shadow-rose-500/5' : 
        'border-slate-800/80 bg-[#1e1e1e] shadow-md shadow-slate-950/10'}`}>
      
      {/* Header */}
      <div className={`flex items-center justify-between px-4 py-2.5 border-b 
        ${isOutput ? 'bg-emerald-500/5 border-emerald-500/10' : 
          isError ? 'bg-rose-500/5 border-rose-500/10' : 
          'bg-[#252526] border-white/5'}`}>
        
        <div className="flex items-center gap-3">
          {isTerminal && (
            <div className="flex gap-1.5">
              <div className="h-2.5 w-2.5 rounded-full bg-[#ff5f56]" />
              <div className="h-2.5 w-2.5 rounded-full bg-[#ffbd2e]" />
              <div className="h-2.5 w-2.5 rounded-full bg-[#27c93f]" />
            </div>
          )}
          <div className="flex items-center gap-2">
            {isOutput ? (
              <Terminal className="h-3.5 w-3.5 text-emerald-400" />
            ) : isError ? (
              <AlertCircle className="h-3.5 w-3.5 text-rose-400" />
            ) : (
              <Code className="h-3.5 w-3.5 text-teal-400" />
            )}
            <span className={`text-[11px] font-black uppercase tracking-widest 
              ${isOutput ? 'text-emerald-400/80' : 
                isError ? 'text-rose-400/80' : 
                'text-slate-400'}`}>
              {isOutput ? 'Execution output' : isError ? 'Execution error' : (language || 'code')}
            </span>
          </div>
        </div>

        <button
          type="button"
          aria-label="Copy code"
          aria-disabled={copying}
          onClick={handleCopy}
          className="flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-bold text-slate-400 transition-all hover:bg-white/5 hover:text-white active:scale-95 aria-disabled:cursor-wait"
        >
          {copied ? (
            <>
              <Check className="h-3 w-3 text-emerald-400" />
              <span className="text-emerald-400">Copied!</span>
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" />
              <span>{copying ? 'Copying…' : 'Copy'}</span>
            </>
          )}
        </button>
      </div>

      <p role="status" className={copyFailed ? 'px-4 pt-3 text-xs text-rose-300' : 'sr-only'}>
        {copyFailed
          ? 'Unable to copy. Please select the code and copy it manually.'
          : copied ? 'Copied!' : ''}
      </p>

      {/* Content */}
      <div className="select-text p-1">
        <SyntaxHighlighter
          language={isTerminal ? 'text' : (language || 'text')}
          style={vscDarkPlus}
          customStyle={{
            margin: 0,
            padding: '1.25rem',
            background: 'transparent',
            fontSize: '13px',
            lineHeight: '1.6',
          }}
          codeTagProps={{
            style: {
              fontFamily: '"Fira Code", monospace',
              color: isOutput ? '#10b981' : isError ? '#f43f5e' : undefined,
            }
          }}
        >
          {value}
        </SyntaxHighlighter>
      </div>
    </div>
  );
});

function lastBlock(tree: MdRoot) {
  let block: MdNode | undefined = tree;
  while (block && 'children' in block && block.type !== 'paragraph' && block.type !== 'heading') {
    block = block.children.at(-1);
  }
  return block;
}

function preserveOpenMath(this: Processor) {
  const closedFences = new WeakSet<MdNode>();
  const trackFence: Handle = function () {
    if (this.stack.at(-1)?.type !== 'fragment') return;
    const node = this.stack.at(-2);
    if (node?.type === 'code' || node?.type === 'math') closedFences.add(node);
  };
  const data = this.data();
  (data.fromMarkdownExtensions ??= []).push({
    enter: { mathFlowFence: trackFence, codeFencedFence: trackFence },
  });

  return (tree: MdRoot) => {
    const node = lastBlock(tree);
    if (node?.type !== 'code' && node?.type !== 'math') return;
    if (!node.position || !tree.position) return;
    const linesAfter = tree.position.end.line - node.position.end.line;
    if (linesAfter >= (closedFences.has(node) ? 1 : 2)) return;

    if (node.type === 'code') {
      if (node.lang?.split(/\s+/, 1)[0] === 'math') node.lang = null;
    } else {
      const code = node.data?.hChildren?.[0];
      if (code?.type === 'element') delete code.properties.className;
    }
  };
}

const InLink = createContext(false);

// Never load an image named by an answer: the request alone can send data to its host.
function ImageLink({ src = '', alt }: { src?: string; alt?: string }) {
  const inLink = useContext(InLink);
  const label = stripDirectionalOverrides(alt || 'Image');
  const url = normalizeSourceUrl(src.startsWith('//') ? `https:${src}` : src);
  if (!url || inLink) return <>{label}</>;
  return <a href={url} target="_blank" rel="noreferrer">{label} ({new URL(url).host})</a>;
}

const markdownComponents: Components = {
  pre({ node, children, ...props }) {
    const code = node?.children[0];
    if (code?.type === 'element' && code.tagName === 'code') {
      const language = /language-(\w+)/.exec(String(code.properties.className ?? ''))?.[1];
      const value = code.children[0];
      if (language && value?.type === 'text') {
        return <CodeBlock language={language} value={value.value.replace(/\n$/, '')} />;
      }
    }
    return <pre {...props}>{children}</pre>;
  },
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer">
      <InLink.Provider value>{children}</InLink.Provider>
    </a>
  ),
  img: ({ src, alt }) => <ImageLink src={src} alt={alt} />,
};

export default memo(function MarkdownRenderer({
  content, 
  response, 
  tempContext,
  className = "",
  isStreaming = false
}: MarkdownRendererProps) {

  const processedContent = useMemo(() => {
    if (!content) return "";

    // Find all [n] citations
    const matches = Array.from(content.matchAll(/\[(\d+)\]/g));
    if (matches.length === 0) return content;

    // Get citation items to resolve real URLs
    const citationItems = response
      ? buildCitationItems(content, response)
      : (tempContext && tempContext.length > 0 ? buildCitationItemsFromContext(content, tempContext) : []);

    let result = content;
    // Iterate backwards to avoid shifting indices while replacing
    for (let i = matches.length - 1; i >= 0; i--) {
      const match = matches[i];
      const fullMatch = match[0];
      const index = parseInt(match[1], 10);
      const citation = citationItems.find(c => c.index === index);

      if (citation && citation.video_url) {
        const startIdx = match.index!;
        // Replace [n] with [\[n\]](url) so it renders cleanly and is clickable
        result = result.substring(0, startIdx) +
                 `[\\[${index}\\]](${citation.video_url})` +
                 result.substring(startIdx + fullMatch.length);
      }
    }
    return result;
  }, [content, response, tempContext]);

  return (
    <div className="relative min-w-0 max-w-full overflow-hidden">
      <div className={`prose prose-slate prose-base max-w-none 
      prose-headings:font-bold prose-headings:text-slate-900 
      prose-p:leading-[1.75] prose-p:text-slate-800 prose-p:my-4 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0
      prose-strong:font-bold prose-strong:text-slate-900
      prose-ul:my-4 prose-ul:list-disc prose-ul:pl-6
      prose-ol:my-4 prose-ol:list-decimal prose-ol:pl-6
      prose-li:my-1.5 prose-li:leading-relaxed
      prose-a:text-teal-800 prose-a:no-underline hover:prose-a:underline
      prose-code:px-1.5 prose-code:py-0.5 prose-code:rounded-md prose-code:bg-slate-100 prose-code:text-teal-700 prose-code:before:content-none prose-code:after:content-none prose-code:break-words prose-code:whitespace-pre-wrap
      prose-pre:bg-transparent prose-pre:p-0 prose-pre:my-0 prose-pre:max-w-full prose-pre:overflow-x-auto
      prose-table:block prose-table:max-w-full prose-table:overflow-x-auto
      break-words ${className}`}>
      <ReactMarkdown 
        remarkPlugins={isStreaming ? [remarkGfm, remarkMath, preserveOpenMath] : [remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex]}
        components={markdownComponents}
      >
        {processedContent}
      </ReactMarkdown>
    </div>
  </div>
  );
});


