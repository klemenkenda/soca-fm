// The way into the helper from every page of the frame: a button in the corner, on a phone in the bar. For those who are
// logged in and whom the API answers; nobody else sees it. The situation board has no frame and so no helper, and
// neither has a screen on a wall.
import { lazy, Suspense, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { Icon } from '../../shell/icons';
import css from './chat.module.css';
import { useChatState } from './useConversation';

const Chat = lazy(() => import('./Chat'));
const MAPS = /^\/(map|objects)$/;

export function HelperButton({ on, open, setOpen, bar = false }: { on: boolean; open: boolean; setOpen: (v: boolean) => void; bar?: boolean }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const state = useChatState(on);
  if (!state.data || open || state.data.why === 'off' || state.data.why === 'no_key') return null; // nothing to open while it is off
  return (
    <button type="button" className={bar ? css.inBar : css.open} data-map={MAPS.test(pathname) || undefined} aria-label={t('nav.ask')} title={t('nav.ask')} onClick={() => setOpen(true)}>
      <Icon name="chat" size={bar ? 20 : 24} />
    </button>
  );
}

export function HelperPanel({ on, open, setOpen }: { on: boolean; open: boolean; setOpen: (v: boolean) => void }) {
  const state = useChatState(on);
  const there = !!state.data && open;
  // the page beside it has another width now: the maps ask the window for that
  useEffect(() => void window.dispatchEvent(new Event('resize')), [there]);
  return there ? (
    <Suspense fallback={null}>
      <Chat state={state.data} onClose={() => setOpen(false)} />
    </Suspense>
  ) : null;
}
