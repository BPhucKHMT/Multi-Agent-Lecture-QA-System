import type { Nodes } from "mdast";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import { unified } from "unified";

const markdown = unified().use(remarkParse).use(remarkGfm).use(function () {
  const extensions = this.data("fromMarkdownExtensions") ?? [];
  this.data("fromMarkdownExtensions", extensions.flat().map(extension => ({ ...extension, transforms: [] })));
}).use(remarkMath);

export function findCitationMarkers(text: string) {
  const markers: { index: number; marker: string; offset: number }[] = [];
  if (!/\[\d+\]/.test(text)) return markers;

  function visit(node: Nodes) {
    if (node.type === "link" || node.type === "linkReference") return;
    if ("children" in node) node.children.forEach(visit);
    if (node.type !== "text") return;

    const start = node.position?.start.offset;
    const end = node.position?.end.offset;
    if (start === undefined || end === undefined) return;

    for (const match of text.slice(start, end).matchAll(/(?<!\\)(?:\\\\)*(\[(\d+)\])/g)) {
      const [raw, marker, index] = match;
      markers.push({ index: Number(index), marker, offset: start + match.index + raw.length - marker.length });
    }
  }

  visit(markdown.parse(text));
  return markers;
}

export function closeUnfinishedFence(text: string): string {
  const { children } = markdown.parse(`${text}\n\n#`);
  const lastBlock = children[children.length - 1];
  if (lastBlock?.type !== "code" && lastBlock?.type !== "math") return text;

  const start = lastBlock.position?.start.offset;
  const fence = start === undefined ? undefined : /^(?:`{3,}|~{3,}|\${2,})/.exec(text.slice(start))?.[0];
  return fence ? `${text}\n${fence}` : text;
}
