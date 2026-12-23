// The conversation of this visit. The paths are a draft until Developer's part is in main (D-205).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import type { ChatState, Turn } from './types';

const AT = '/api/v1/chat';
const POLL_MS = 1_500;
const KEY = ['chat', 'turns'];

async function call<T>(path: string, method = 'GET', body?: object): Promise<T> {
  const r = await fetch(new Request(new URL(AT + path, window.location.origin), {
    method, headers: { 'X-Requested-With': 'soca', ...(body && { 'Content-Type': 'application/json' }) }, body: body && JSON.stringify(body),
  }));
  if (!r.ok) throw new Error(String(r.status));
  return (r.status === 204 ? undefined : await r.json()) as T;
}

/** Whether it answers now. An error means: not for this reader, and no icon. */
export function useChatState(on: boolean) {
  return useQuery({ queryKey: ['chat', 'state'], queryFn: () => call<ChatState>(''), enabled: on, refetchInterval: 300_000, retry: false });
}

/** The text that went out for one answer. */
export function useSent(id: number, on: boolean) {
  return useQuery({ queryKey: ['chat', 'sent', id], queryFn: () => call<{ text: string }>(`/questions/${id}/sent`), enabled: on, retry: false });
}

export function useConversation() {
  const { i18n } = useTranslation();
  const client = useQueryClient();
  const { pathname } = useLocation();
  const set = (f: (old: Turn[]) => Turn[]) => client.setQueryData<Turn[]>(KEY, (old) => f(old ?? []));
  const turns = useQuery<Turn[]>({
    queryKey: KEY,
    queryFn: async () => {
      const now = client.getQueryData<Turn[]>(KEY);
      if (!now) return (await call<{ items: Turn[] }>('/questions')).items; // what is kept from the last 7 days
      const last = now.at(-1);
      if (!last || last.state === 'done' || last.state === 'failed') return now;
      const next = await call<Turn>(`/questions/${last.id}`);
      if (next.state === 'done' || next.state === 'failed') void client.invalidateQueries({ queryKey: ['chat', 'state'] });
      return [...now.slice(0, -1), next];
    },
    refetchInterval: (q) => (['queued', 'working'].includes(q.state.data?.at(-1)?.state ?? '') ? POLL_MS : false),
    gcTime: Infinity,
    staleTime: Infinity,
  });
  const ask = useMutation({
    mutationFn: (question: string) => call<Turn>('/questions', 'POST', { question, lang: i18n.language.startsWith('sl') ? 'sl' : 'en', page: pathname, after: turns.data?.at(-1)?.id ?? null }),
    onSuccess: (turn) => set((old) => [...old, turn]),
    // a limit, switched off, or one still being answered in another window
    onError: () => void client.invalidateQueries({ queryKey: ['chat', 'state'] }),
  });
  const clear = useMutation({ mutationFn: () => call('/questions', 'DELETE'), onSuccess: () => set(() => []) });
  return { turns: turns.data ?? [], ask: ask.mutate, refused: ask.isError, clear: () => clear.mutate() };
}
