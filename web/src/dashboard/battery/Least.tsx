// The least agreed power by year, with the act that says so: the later years are reckoned with the later shares.
import { useWords } from '../radiation/words';
import { AMENDED } from './data';

export function Least({ first, share, later }: { first?: number | null; share: number; later?: { year: number; smallest_power: number }[] }) {
  const { t, num } = useWords();
  if (first == null) return null; // stored before the years were told apart
  const steps = [{ year: first, smallest_power: share }, ...(later ?? [])];
  const said = steps.map((s, i) => t(i > 0 && i === steps.length - 1 ? 'gridBattery.how.leastFrom' : 'gridBattery.how.leastIn', { share: num(100 * s.smallest_power), year: s.year }));
  return <li>{t('gridBattery.how.least', { steps: said.join(', '), first })} <a href={AMENDED} target="_blank" rel="noreferrer">{t('gridBattery.how.amended')}</a></li>;
}
