// What is new on the site, at the icon of the person who is logged in (D-190). Never a warning, so in the site's own colour.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { api, unwrap } from '../api/client';
import { useMe, type Me } from '../api/queries';
import { sayWhen } from '../format';
import { Icon } from './icons';
import css from './News.module.css';

const QUARTER = 900_000;
const FIRST = 3;
const ICONS = { dashboard: 'dashboards', source: 'catalogue', fix: 'wrench', feature: 'star' };

/** How many are unread. The number comes with the answer about the person, which every page has asked for already, and
 * is asked again every 15 minutes while the page is in sight. Used once, in the frame. */
export function useUnread(): number {
  const me = useMe({ refetchInterval: QUARTER }).data;
  return me?.news_unread ?? 0;
}

export function NewsCount({ n }: { n: number }) {
  return n > 0 ? (
    <span className={css.count} aria-hidden="true">
      {n > 99 ? '99+' : n}
    </span>
  ) : null;
}

/** The list, asked for when it is opened. Being shown is being read: the number goes at once, the dots stay until the
 * list is closed. */
export function NewsList({ all = false, onLeave }: { all?: boolean; onLeave: () => void }) {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const [open, setOpen] = useState(all);
  const [now] = useState(() => Date.now());
  const news = useQuery({
    queryKey: ['news', i18n.language],
    queryFn: () => unwrap(api.GET('/api/v1/news')),
    staleTime: Infinity, // it stays as it is while it is read
    gcTime: 0, // and is asked for anew the next time
  });
  const { mutate } = useMutation({
    mutationFn: (news_id: number) => unwrap(api.POST('/api/v1/news/seen', { body: { news_id } })),
    onSuccess: () => client.setQueryData<Me>(['me'], (was) => was && { ...was, news_unread: 0 }),
  });
  const items = news.data?.items ?? [];
  const newest = news.data?.unread ? Math.max(...items.map((n) => n.news_id)) : 0;
  useEffect(() => {
    if (newest > 0) mutate(newest);
  }, [newest, mutate]);
  if (news.isPending) return <p className={css.note}>{t('state.loading')}</p>;
  if (news.isError) return <p className={css.note}>{t('news.failed')}</p>;
  if (items.length === 0) return <p className={css.note}>{t('news.none')}</p>;
  const shown = open ? items : items.slice(0, FIRST);
  return (
    <>
      <ul className={css.list}>
        {shown.map((n) => (
          <li key={n.news_id} data-new={n.unread || undefined}>
            <span className={css.kind} data-kind={n.kind} role="img" aria-label={t(`news.kind.${n.kind}`)} title={t(`news.kind.${n.kind}`)}>
              <Icon name={ICONS[n.kind]} size={16} />
            </span>
            <Link to={n.link} onClick={onLeave}>
              {n.title}
            </Link>
            {n.unread && <span className={css.hidden}> ({t('news.isNew')})</span>}
            <p>{n.text}</p>
            <time dateTime={n.sent_at}>{sayWhen(n.sent_at, i18n.language, now)}</time>
          </li>
        ))}
      </ul>
      {!open && items.length > FIRST && (
        <button type="button" className={css.older} onClick={() => setOpen(true)}>
          {t('news.older')}
        </button>
      )}
    </>
  );
}

/** On a phone the person's icon is in the folded menu, so the news have it in the bar too. */
export function BarNews({ who, unread }: { who: string; unread: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener('mousedown', away, true);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', away, true);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  return (
    <div className={css.bar} ref={box}>
      <button
        ref={button}
        type="button"
        className={css.bell}
        aria-expanded={open}
        aria-controls="bar-news"
        aria-label={unread > 0 ? t('news.titleNew', { count: unread }) : t('news.title')}
        onClick={() => setOpen((was) => !was)}
      >
        <span aria-hidden="true">{who}</span>
        <NewsCount n={unread} />
      </button>
      {open && (
        <section id="bar-news" className={css.sheet} aria-labelledby="bar-news-title">
          <header>
            <h2 id="bar-news-title">{t('news.title')}</h2>
            <button type="button" aria-label={t('news.close')} onClick={close}>
              ✕
            </button>
          </header>
          <NewsList all onLeave={() => setOpen(false)} />
        </section>
      )}
    </div>
  ); // prettier-ignore
}
