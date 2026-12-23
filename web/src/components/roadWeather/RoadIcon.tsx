import type { RoadMark } from './glyphs';
import css from './roadWeather.module.css';
import { roadSvg } from './svg';

export function RoadIcon({ kind, inline = false }: { kind: RoadMark; inline?: boolean }) {
  return <span className={`${css.icon} ${inline ? css.inline : ''}`} data-road={kind} aria-hidden="true" dangerouslySetInnerHTML={{ __html: roadSvg(kind) }} />;
}
