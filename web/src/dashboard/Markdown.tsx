// The Markdown of text widgets: headings, lists, paragraphs, bold and links, made into elements.
// Nothing is ever put in as HTML, and a link goes to the web or to a page of ours only.
import type { ReactNode } from 'react';
import { Link } from '../components/Link';

const INLINE = /\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)\s]+)\)/g;

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    const key = m.index;
    const [whole, bold, words, target = ''] = m;
    out.push(text.slice(at, key));
    at = key + whole.length;
    if (bold) out.push(<strong key={key}>{bold}</strong>);
    else if (/^https?:\/\//i.test(target))
      out.push(
        <a key={key} href={target} target="_blank" rel="noreferrer noopener">
          {words}
        </a>,
      );
    else if (/^\/(?![/\\])/.test(target))
      out.push(
        <Link key={key} to={target}>
          {words}
        </Link>,
      );
    else out.push(words); // any other scheme: the words without the link
  }
  out.push(text.slice(at));
  return out;
}

type Block = { kind: 'heading' | 'sub' | 'list' | 'words'; lines: string[] };

function blocks(text: string): Block[] {
  const out: Block[] = [];
  let open: Block | undefined; // a list or a paragraph that the next line may go on with
  for (const line of text.split(/\r?\n/)) {
    const heading = /^(#{1,3})\s+(.+)/.exec(line);
    const item = /^\s*[-*]\s+(.+)/.exec(line);
    if (heading) {
      out.push({ kind: heading[1] === '#' ? 'heading' : 'sub', lines: [heading[2]!] });
      open = undefined;
    } else if (!line.trim()) open = undefined;
    else {
      const kind = item ? 'list' : 'words';
      if (open?.kind !== kind) out.push((open = { kind, lines: [] }));
      open.lines.push(item ? item[1]! : line);
    }
  }
  return out;
}

export function Markdown({ text }: { text: string }) {
  return (
    <>
      {blocks(text).map((b, i) =>
        b.kind === 'heading' ? (
          <h3 key={i}>{inline(b.lines[0]!)}</h3>
        ) : b.kind === 'sub' ? (
          <h4 key={i}>{inline(b.lines[0]!)}</h4>
        ) : b.kind === 'list' ? (
          <ul key={i}>
            {b.lines.map((line, j) => (
              <li key={j}>{inline(line)}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{inline(b.lines.join(' '))}</p>
        ),
      )}
    </>
  );
}
