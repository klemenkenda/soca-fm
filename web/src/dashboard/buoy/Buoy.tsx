// The buoy Vida on a dashboard: a chunk of its own, loaded by who opens it.
import { Answer, Forbidden } from '../../components/states';
import type { Of } from '../spec';
import { Currents, Layers, Roses, Storms, Year } from './Charts';
import { useBuoy } from './data';
import { Scene } from './Scene';

const VIEWS = { scene: Scene, currents: Currents, year: Year, layers: Layers, rose: Roses, storms: Storms };

export default function Buoy({ view }: { view: NonNullable<Of<'buoy'>['view']> }) {
  const buoy = useBuoy();
  const View = VIEWS[view];
  return <Answer query={buoy}>{(series) => (series.size ? <View buoy={series} /> : <Forbidden />)}</Answer>;
}
