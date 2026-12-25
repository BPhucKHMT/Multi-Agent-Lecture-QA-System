import type { Nodes } from "mdast";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkParse from "remark-parse";
import remarkStringify from "remark-stringify";
import { unified } from "unified";

const markdown = unified().use(remarkParse).use(remarkGfm).use(remarkMath).use(remarkStringify, {
  unsafe: [{ character: "&", after: "[#A-Za-z]", inConstruct: ["destinationLiteral", "destinationRaw"] }],
});

const LITERAL_NODES = ["code", "inlineCode", "math", "inlineMath"];

// Blanks code and math without moving other text, so their bracketed indexes are not read as citations.
export function maskCodeAndMath(text: string): string {
  if (!/\[\d+\]/.test(text)) return text;
  // The parser's offsets skip a leading BOM.
  const shift = text.startsWith("\uFEFF") ? 1 : 0;
  let masked = text;

  function visit(node: Nodes) {
    if (LITERAL_NODES.includes(node.type)) {
      const start = node.position?.start.offset;
      const end = node.position?.end.offset;
      if (start !== undefined && end !== undefined) {
        masked = masked.slice(0, start + shift) + " ".repeat(end - start) + masked.slice(end + shift);
      }
    } else if ("children" in node) {
      node.children.forEach(visit);
    }
  }

  visit(markdown.parse(text));
  return masked;
}

export function findStudyNoteMarkers(text: string): string[] {
  const markers: string[] = [];
  if (!/\[\d+\]/.test(text)) return markers;
  const source = text.replace(/^\uFEFF/, "");
  const hasMarkerEscapes = /\\(?:\[|\])|&(?:bsol|lbrack|lsqb|rbrack|rsqb);/.test(text)
    || /&#(?:0{0,5}(?:4[89]|5[0-7]|9[1-3])|[xX]0{0,4}(?:3\d|5[B-Db-d]));/.test(text);

  function visit(node: Nodes) {
    if (node.type === "link" || node.type === "linkReference") return;
    if ("children" in node) node.children.forEach(visit);
    if (node.type !== "text") return;

    const start = node.position?.start.offset;
    const end = node.position?.end.offset;
    const prose = start !== undefined && end !== undefined
      ? source.slice(start, end)
      : hasMarkerEscapes ? "" : node.value;
    for (const [, marker] of prose.matchAll(/(?<!\\)(?:\\\\)*(\[\d+\])/g)) {
      markers.push(marker);
    }
  }

  visit(markdown.parse(text));
  return markers;
}

function hasReferenceDefinitions(node: Nodes): boolean {
  return node.type === "definition" || node.type === "footnoteDefinition"
    || ("children" in node && node.children.some(hasReferenceDefinitions));
}

export function isolateMathReferences(answer: string, fields: string[]): string[] {
  const answerHasDefinitions = answer.includes("]:") && hasReferenceDefinitions(markdown.parse(answer));
  const original = [answer, ...fields].join("\n").toLowerCase();
  let prefix = "puq-math-";
  while (original.includes(prefix)) prefix += "-";

  return fields.map((text, index) => {
    if (!text.includes("[") || (!answerHasDefinitions && !text.includes("]:"))) return text;

    const tree = markdown.parse(text);
    if (!answerHasDefinitions && !hasReferenceDefinitions(tree)) return text;

    const labels = new Map<string, string>();
    function visit(node: Nodes) {
      if ("identifier" in node) {
        const label = labels.get(node.identifier) ?? `${prefix}${index + 1}-${labels.size + 1}`;
        labels.set(node.identifier, label);
        node.identifier = node.label = label;
      }
      if ("children" in node) node.children.forEach(visit);
    }

    visit(tree);
    return markdown.stringify(tree).trimEnd();
  });
}

export function closeUnfinishedBlock(text: string): string {
  const { children } = markdown.parse(`${text}\n\n#`);
  const lastBlock = children[children.length - 1];
  if (lastBlock?.type === "html" && /^ *<pre(?=[\s>]|$)/i.test(lastBlock.value)) return `${text}\n</pre>`;
  if (lastBlock?.type !== "code" && lastBlock?.type !== "math") return text;

  const start = lastBlock.position?.start.offset;
  const source = text.replace(/^\uFEFF/, "");
  const fence = start === undefined ? undefined : /^(?:`{3,}|~{3,}|\${2,})/.exec(source.slice(start))?.[0];
  return fence ? `${text}\n${fence}` : text;
}
