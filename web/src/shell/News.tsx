// What is new on the site, at the icon of the person who is logged in (D-190). Never a warning, so in the site's own colour.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { api, unwrap, type Schemas } from '../api/client';
import { useMe } from '../api/queries';
import { sayWhen } from '../format';
import css from './News.module.css';

type News = Schemas['News'];
const QUARTER = 900_000;
const FIRST = 3;

/** Asked with the page and then every 15 minutes while the page is in sight; not at all for a visitor. */
export function useNews(): News | undefined {
  const { i18n } = useTranslation();
  const me = useMe().data;
  return useQuery({
    queryKey: ['news', i18n.language],
    queryFn: () => unwrap(api.GET('/api/v1/news')),
    enabled: me?.via === 'session' && !me.anonymous,
    staleTime: QUARTER,
    refetchInterval: QUARTER,
    refetchOnWindowFocus: false,
  }).data;
}

export function NewsCount({ n }: { n: number }) {
  return n > 0 ? (
    <span className={css.count} aria-hidden="true">
      {n > 99 ? '99+' : n}
    </span>
  ) : null;
}

/** The list. Being shown is being read: the number goes at once, the dots stay until the list is closed. */
export function NewsList({ news, all = false, onLeave }: { news: News; all?: boolean; onLeave: () => void }) {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const [open, setOpen] = useState(all);
  const [now] = useState(() => Date.now());
  const { mutate } = useMutation({
    mutationFn: (news_id: number) => unwrap(api.POST('/api/v1/news/seen', { body: { news_id } })),
    onSuccess: () => client.setQueriesData<News>({ queryKey: ['news'] }, (was) => was && { ...was, unread: 0 }),
  });
  const newest = Math.max(0, ...news.items.map((n) => n.news_id));
  const unread = news.unread > 0;
  useEffect(() => {
    if (unread && newest > 0) mutate(newest);
  }, [unread, newest, mutate]);
  useEffect(
    () => () => {
      client.setQueriesData<News>(
        { queryKey: ['news'] },
        (was) => was && (was.unread > 0 ? was : { ...was, items: was.items.map((n) => ({ ...n, unread: false })) }),
      );
    },
    [client],
  );
  const shown = open ? news.items : news.items.slice(0, FIRST);
  return (
    <>
      <ul className={css.list}>
        {shown.map((n) => (
          <li key={n.news_id} data-new={n.unread || undefined}>
            <Link to={n.link} onClick={onLeave}>
              {n.title}
            </Link>
            {n.unread && <span className={css.hidden}> ({t('news.isNew')})</span>}
            <p>{n.text}</p>
            <time dateTime={n.sent_at}>{sayWhen(n.sent_at, i18n.language, now)}</time>
          </li>
        ))}
      </ul>
      {!open && news.items.length > FIRST && (
        <button type="button" className={css.older} onClick={() => setOpen(true)}>
          {t('news.older')}
        </button>
      )}
    </>
  );
}

/** On a phone the person's icon is in the folded menu, so the news have it in the bar too. */
export function BarNews({ who }: { who: string }) {
  const { t } = useTranslation();
  const news = useNews();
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
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);
  if (!news || news.items.length === 0) return null;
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
        aria-label={news.unread > 0 ? t('news.titleNew', { count: news.unread }) : t('news.title')}
        onClick={() => setOpen((was) => !was)}
      >
        <span aria-hidden="true">{who}</span>
        <NewsCount n={news.unread} />
      </button>
      {open && (
        <section id="bar-news" className={css.sheet} aria-labelledby="bar-news-title">
          <header>
            <h2 id="bar-news-title">{t('news.title')}</h2>
            <button type="button" aria-label={t('news.close')} onClick={close}>
              ✕
            </button>
          </header>
          <NewsList news={news} all onLeave={() => setOpen(false)} />
        </section>
      )}
    </div>
  ); // prettier-ignore
}
