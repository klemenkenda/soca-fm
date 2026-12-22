// Lake Cerknica on a dashboard: a chunk of its own, loaded by who opens it.
import { Answer } from '../../components/states';
import type { Of } from '../spec';
import { useHistory } from './data';
import { SameDay, Year, Years } from './Pictures';
import { Scene } from './Scene';

const VIEWS = { scene: Scene, sameday: SameDay, year: Year, years: Years };

export default function LakeCerknica({ view }: { view: NonNullable<Of<'lake'>['view']> }) {
  const history = useHistory();
  const View = VIEWS[view];
  return <Answer query={history}>{(lake) => <View lake={lake} />}</Answer>;
}
