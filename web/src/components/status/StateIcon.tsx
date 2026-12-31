// The one mark of a state: green, orange or red, and a shape of its own for each, so that it is read
// without the colour too. Grey: nothing is expected, or nothing is known.
import { useTranslation } from 'react-i18next';

import type { State } from '../../api/queries';
import css from './status.module.css';

const ROUND = 'M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20Z';
const SHAPE: Record<State, { body: string; sign: string }> = {
  ok: { body: ROUND, sign: 'm7.5 12.4 3 3 6-6.4' },
  warning: { body: 'M12 2 23 21.5H1Z', sign: 'M12 9v6M12 18.3v.1' },
  critical: { body: 'M8 2h8l6 6v8l-6 6H8l-6-6V8Z', sign: 'm8.5 8.5 7 7M15.5 8.5l-7 7' },
  off: { body: ROUND, sign: 'M8 12h8' },
  unknown: { body: ROUND, sign: 'M9.3 9.5a2.7 2.7 0 1 1 3.8 2.5c-.8.4-1.1.9-1.1 1.8M12 17v.1' },
};

/** `label`: what the state is called where the usual word does not fit, as for a sensor. */
export function StateIcon({ state, size = 24, label }: { state: State; size?: number; label?: string }) {
  const { t } = useTranslation();
  return (
    <svg
      className={css.icon}
      data-state={state}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      role="img"
      aria-label={label ?? t(`status.state.${state}`)}
    >
      <path className={css.iconBody} d={SHAPE[state].body} />
      <path className={css.iconSign} d={SHAPE[state].sign} />
    </svg>
  );
}
