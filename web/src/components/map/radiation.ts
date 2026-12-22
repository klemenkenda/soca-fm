// The stations of the radiation early-warning network by their newest reading. The levels are URSJV's own,
// the same as of the alert rules (dose_rate_warning and dose_rate_alarm in rules.csv).
import { colourOf } from '../catalogue/fields';

export const RADIATION_SOURCE = 'radioaktivnost';
const WARNING = 250; // nSv/h
const ALARM = 500;
const FRESH_S = 6 * 3600; // as `fresh_for` of the rules: an older reading says nothing of now

export const DOSE_LEVELS = [
  { level: 'normal', colour: colourOf('radiation') },
  { level: 'warning', colour: 'var(--state-warning)' },
  { level: 'alarm', colour: 'var(--rose)' },
  { level: 'silent', colour: 'var(--field-other)' },
] as const;
export type DoseLevel = (typeof DOSE_LEVELS)[number]['level'];

export function doseLevel(reading: { value?: number | null; age_s: number } | undefined): DoseLevel {
  if (reading?.value == null || reading.age_s > FRESH_S) return 'silent';
  return reading.value >= ALARM ? 'alarm' : reading.value >= WARNING ? 'warning' : 'normal';
}

export const doseColour = (level: DoseLevel) => DOSE_LEVELS.find((l) => l.level === level)!.colour;
