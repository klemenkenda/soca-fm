// The way into the helper from every page of the frame: a button in the corner, on a phone in the bar. For those who are
// logged in, while the helper is switched on: `me.chat` says it, so that no page asks anything more for the button. The situation board has no frame and so no helper, and
// neither has a screen on a wall.
import { lazy, Suspense, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { Icon } from '../../shell/icons';
import css from './chat.module.css';
import type { ChatState } from './types';
import { useChatState } from './useConversation';

const Chat = lazy(() => import('./Chat'));
const OFF: ChatState = { ready: false, why: 'off', left_today: 0, opens_at: null };
const MAPS = /^\/(map|objects)$/;

export function HelperButton({ on, open, setOpen, bar = false }: { on: boolean; open: boolean; setOpen: (v: boolean) => void; bar?: boolean }) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  if (!on || open) return null;
  return (
    <button type="button" className={bar ? css.inBar : css.open} data-map={MAPS.test(pathname) || undefined} aria-label={t('nav.ask')} title={t('nav.ask')} onClick={() => setOpen(true)}>
      <Icon name="chat" size={bar ? 20 : 24} />
    </button>
  );
}

export function HelperPanel({ on, open, setOpen }: { on: boolean; open: boolean; setOpen: (v: boolean) => void }) {
  const { data, isError } = useChatState(on && open);
  const state = data ?? (isError ? OFF : undefined);
  const there = on && open && !!state;
  // the page beside it has another width now: the maps ask the window for that
  useEffect(() => void window.dispatchEvent(new Event('resize')), [there]);
  return there ? (
    <Suspense fallback={null}>
      <Chat state={state} onClose={() => setOpen(false)} />
    </Suspense>
  ) : null;
}
