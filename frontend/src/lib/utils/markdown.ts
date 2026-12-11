import type { Nodes } from "mdast";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import remarkStringify from "remark-stringify";
import { unified } from "unified";

const markdown = unified().use(remarkParse).use(remarkGfm).use(remarkMath).use(remarkStringify);

export function findStudyNoteMarkers(text: string): string[] {
  const markers: string[] = [];
  if (!/\[\d+\]/.test(text)) return markers;

  function visit(node: Nodes) {
    if (node.type === "link" || node.type === "linkReference") return;
    if ("children" in node) node.children.forEach(visit);
    if (node.type !== "text") return;

    const start = node.position?.start.offset;
    const end = node.position?.end.offset;
    const prose = start === undefined || end === undefined ? node.value : text.slice(start, end);
    for (const [, marker] of prose.matchAll(/(?<!\\)(?:\\\\)*(\[\d+\])/g)) {
      markers.push(marker);
    }
  }

  visit(markdown.parse(text));
  return markers;
}

export function isolateMathReferences(text: string, prefix: string): string {
  if (!text.includes("[")) return text;

  const tree = markdown.parse(text);
  const labels = new Map<string, string>();
  function visit(node: Nodes) {
    if ("identifier" in node) {
      const label = labels.get(node.identifier) ?? `${prefix}-${labels.size + 1}`;
      labels.set(node.identifier, label);
      node.identifier = node.label = label;
    }
    if ("children" in node) node.children.forEach(visit);
  }

  visit(tree);
  return markdown.stringify(tree).trimEnd();
}

export function closeUnfinishedFence(text: string): string {
  const { children } = markdown.parse(`${text}\n\n#`);
  const lastBlock = children[children.length - 1];
  if (lastBlock?.type !== "code" && lastBlock?.type !== "math") return text;

  const start = lastBlock.position?.start.offset;
  const fence = start === undefined ? undefined : /^(?:`{3,}|~{3,}|\${2,})/.exec(text.slice(start))?.[0];
  return fence ? `${text}\n${fence}` : text;
}
