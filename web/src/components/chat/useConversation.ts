// The conversation of the person who is logged in (D-205): our server keeps it for 7 days.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { api, unwrap } from '../../api/client';
import { useMe } from '../../api/queries';
import type { Turn } from './types';

const POLL_MS = 1_500;
/** A question goes on from the one before only for so long: later it is a new matter, and the old words stay here. */
const GOES_ON_MS = 3_600_000;

/** Whether it answers now. An error means: not for this reader, and no icon. */
export function useChatState(on: boolean) {
  return useQuery({ queryKey: ['chat', 'state'], queryFn: () => unwrap(api.GET('/api/v1/chat')), enabled: on, refetchInterval: 300_000, retry: false });
}

/** The text that went out for one answer. */
export function useSent(id: number, on: boolean) {
  return useQuery({ queryKey: ['chat', 'sent', id], queryFn: () => unwrap(api.GET('/api/v1/chat/questions/{turn_id}/sent', { params: { path: { turn_id: id } } })), enabled: on, retry: false });
}

export function useConversation() {
  const { i18n } = useTranslation();
  const client = useQueryClient();
  const KEY = ['chat', 'turns', useMe().data?.login ?? '']; // never the words of the one who sat here before
  const { pathname } = useLocation();
  const set = (f: (old: Turn[]) => Turn[]) => client.setQueryData<Turn[]>(KEY, (old) => f(old ?? []));
  const turns = useQuery<Turn[]>({
    queryKey: KEY,
    queryFn: async () => {
      const now = client.getQueryData<Turn[]>(KEY);
      if (!now) return (await unwrap(api.GET('/api/v1/chat/questions'))).items; // what is kept from the last 7 days
      const last = now.at(-1);
      if (!last || last.state === 'done' || last.state === 'failed') return now;
      const next = await unwrap(api.GET('/api/v1/chat/questions/{turn_id}', { params: { path: { turn_id: last.id } } }));
      if (next.state === 'done' || next.state === 'failed') void client.invalidateQueries({ queryKey: ['chat', 'state'] });
      return [...now.slice(0, -1), next];
    },
    refetchInterval: (q) => (['queued', 'working'].includes(q.state.data?.at(-1)?.state ?? '') ? POLL_MS : false),
    gcTime: Infinity,
    staleTime: Infinity,
  });
  const last = turns.data?.at(-1);
  const ask = useMutation({
    mutationFn: (question: string) => unwrap(api.POST('/api/v1/chat/questions', { body: { question, lang: i18n.language.startsWith('sl') ? 'sl' : 'en', page: /^\/[\w/-]*$/.test(pathname) ? pathname : null, after: last && Date.now() - Date.parse(last.asked_at) < GOES_ON_MS ? last.id : null } })),
    onSuccess: (turn) => set((old) => [...old, turn]),
    // a limit, switched off, or one still being answered in another window
    onError: () => void client.invalidateQueries({ queryKey: ['chat', 'state'] }),
  });
  const clear = useMutation({ mutationFn: () => unwrap(api.DELETE('/api/v1/chat/questions')), onSuccess: () => set(() => []) });
  // the question stands there at once, before the server has taken it
  const put: Turn[] = ask.isPending ? [{ id: 0, question: ask.variables, lang: 'sl', state: 'queued', blocks: [], suggestions: [], asked_at: '' }] : [];
  return { turns: [...(turns.data ?? []), ...put], ask: ask.mutate, refused: ask.isError, clear: () => clear.mutate() };
}
