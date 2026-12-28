import css from './battery.module.css';
import type { Step } from './solar';

const Panels = () => (
  <g>
    <path d="M22 60V44M44 60V36" className={css.post} />
    <path d="M8 48L26 24H64L46 48Z" className={css.panel} />
    <path d="M17 36H55M20.7 48L38.7 24M33.3 48L51.3 24" className={css.cells} />
  </g>
);
const Box = () => (
  <g>
    <rect x={84} y={30} width={40} height={30} rx={3} className={css.box} />
    <rect x={89} y={35} width={30} height={20} rx={1.5} className={css.empty} />
    <rect x={89} y={35} width={21} height={20} rx={1.5} className={css.full} />
    <rect x={98} y={26} width={12} height={4} rx={1} className={css.box} />
  </g>
);

/** What stands at the place, and by how many wires it is connected. */
export function Drawn({ step }: { step: Step }) {
  const [sun, battery] = [step !== 'battery', step !== 'solar'];
  return (
    <svg viewBox="0 0 190 68" className={css.drawn} aria-hidden="true">
      <path d="M2 60.500H188" className={css.ground} />
      {sun && <circle cx={14} cy={12} r={7} className={css.sun} />}
      {sun && <Panels />}
      {battery && <Box />}
      {step === 'one' && <path d="M56 40H84M124 45H166" className={css.wire} />}
      {(step === 'solar' || step === 'own') && <path d="M60 28C90 8 130 8 166 22" className={css.wire} />}
      {(step === 'battery' || step === 'own') && <path d="M124 45H166" className={css.wire} />}
      <path d="M166 60L172 8L178 60M160 20H184M163 32H181M168 44L177 52M176 44L167 52" className={css.pylon} />
    </svg>
  ); // prettier-ignore
}
