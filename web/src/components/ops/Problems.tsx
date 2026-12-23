// The open problems of the machines. Beside them stands the assistant (D-203), in a chunk of its own: until it is
// there, or for whom it is not, the list is the same without it.
import { lazy, Suspense, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTime } from '../../format';
import page from '../../pages/page.module.css';

const Assisted = lazy(() => import('../assist/Assisted'));

export interface OpenProblem {
  level?: string;
  title?: string;
  text?: string;
  /** seconds since the epoch */
  since?: number;
  key?: string;
  /** the name of the machine, where the list is of more than one */
  machine?: string | null;
  /** what the machine does: this and the key name the problem to the assistant */
  role?: string | null;
}

export function Problems({ items, whole = false }: { items: OpenProblem[]; /** all machines are here: the whole state can be assessed */ whole?: boolean }) {
  return (
    <Suspense fallback={<ProblemList items={items} />}>
      <Assisted items={items} whole={whole} />
    </Suspense>
  );
}

export function ProblemList({ items, side, below }: { items: OpenProblem[]; side?: (p: OpenProblem) => ReactNode; below?: (p: OpenProblem) => ReactNode }) {
  const { t, i18n } = useTranslation();
  if (items.length === 0) return <p className={page.hint}>{t('ops.noProblems')}</p>;
  return (
    <ul className={page.problems}>
      {items.map((p, i) => (
        <li key={`${p.role ?? p.machine}-${p.key ?? p.title}-${i}`} data-level={p.level}>
          <div className={page.problem}>
            <div>
              <span lang="en">{p.title}</span>
              <small>
                {p.machine && <><span className={page.chip}>{p.machine}</span>{' '}</>}
                <span lang="en">{p.text}</span>
                {p.since != null && ` (${formatTime(p.since * 1000, i18n.language)})`}
              </small>
            </div>
            {side?.(p)}
          </div>
          {below?.(p)}
        </li>
      ))}
    </ul>
  );
}
