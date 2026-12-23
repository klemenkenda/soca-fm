import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import css from './battery.module.css';

const round = (v: number) => Math.round(v * 100) / 100;

/** A slider with a field for the exact number, which may go beyond the slider. */
export function Field({ label, unit, value, step, slider, field, estimate, note, onChange }: {
  label: string;
  unit: string;
  value: number;
  step: number;
  slider: readonly [number, number];
  field: readonly [number, number];
  estimate: boolean;
  note: string;
  onChange: (v: number) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  // what is being typed: "1" on the way to "1000" is not yet a size
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <div className={css.field}>
      <span id={id}>{label}, {unit} {estimate && <em>{t('gridBattery.estimate')}</em>}</span>
      <input type="range" aria-labelledby={id} aria-valuetext={`${round(value)} ${unit}`} min={slider[0]} max={slider[1]} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
      <input
        type="number" aria-labelledby={id} inputMode="decimal" step="any" min={field[0]} max={field[1]} value={typed ?? round(value)}
        onChange={(e) => {
          setTyped(e.target.value);
          const v = e.target.valueAsNumber;
          if (v >= field[0] && v <= field[1]) onChange(v);
        }}
        onBlur={() => {
          const v = typed === null || typed === '' ? NaN : Number(typed);
          if (Number.isFinite(v)) onChange(Math.min(field[1], Math.max(field[0], v)));
          setTyped(null);
        }}
      />
      <small>{note}</small>
    </div>
  ); // prettier-ignore
}
