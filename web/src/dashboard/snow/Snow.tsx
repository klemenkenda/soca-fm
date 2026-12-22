// The snow at Kredarica on a dashboard: a chunk of its own, loaded by who opens it.
import { Answer } from '../../components/states';
import type { Of } from '../spec';
import { useSnow } from './data';
import { All, Ranking, SameDay, Winter } from './Pictures';
import { Scene } from './Scene';

const VIEWS = { scene: Scene, winter: Winter, winters: Ranking, sameday: SameDay, years: All };

export default function SnowAtKredarica({ view }: { view: NonNullable<Of<'snow'>['view']> }) {
  const query = useSnow();
  const View = VIEWS[view];
  return <Answer query={query}>{(snow) => <View snow={snow} />}</Answer>;
}
