// The assistant that assesses open problems when an operator asks (D-203). It advises only.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from './client';
import { retryRefused } from './refused';

export type Assist = Schemas['Assist'];
/** With questions about alerts, which docs/openapi.json does not have yet: once it does, these are the generated types. */
type About = 'problem' | 'state' | 'alert';
type Cover = Omit<Schemas['Assessment']['covers'][number], 'machine'> & { machine?: string | null };
export type Assessment = Omit<Schemas['Assessment'], 'about' | 'covers'> & { about: About; covers: Cover[]; alert_ids?: number[] | null };
export type AssistAnswer = Schemas['AssistAnswer'];
export type AssistCase = Schemas['AssistCase'];
export type Asked = Omit<Schemas['AssessmentRequest'], 'about'> & { about: About; alert_ids?: number[] };
type Said = Schemas['VerdictRequest'];

const POLL_MS = 2_000;
const CALM_MS = 60_000;

export const underWay = (a: Pick<Assessment, 'state'> | undefined) => a?.state === 'queued' || a?.state === 'thinking';

/** Whether it answers now, what it has cost and how often it was right. An error means: not for this reader. */
export function useAssist() {
  return useQuery({ queryKey: ['assist'], queryFn: () => unwrap(api.GET('/api/v1/ops/assist')), refetchInterval: CALM_MS, retry: (n, e) => retryRefused(n, e) });
}

/** The newest assessment of each open problem, and of the whole state. */
export function useAssessments(enabled: boolean) {
  return useQuery({
    queryKey: ['assessments', 'open'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/assessments', { params: { query: { open: true } } })) as Promise<{ items: Assessment[] }>,
    enabled,
    refetchInterval: (query) => (query.state.data?.items.some(underWay) ? POLL_MS : CALM_MS),
  });
}

/** One assessment, also of a problem that is over. */
export function useAssessment(id: number) {
  return useQuery({
    queryKey: ['assessments', id],
    queryFn: () => unwrap(api.GET('/api/v1/ops/assessments/{assessment_id}', { params: { path: { assessment_id: id } } })) as Promise<Assessment>,
    refetchInterval: (query) => (underWay(query.state.data) ? POLL_MS : false),
    retry: (n, e) => retryRefused(n, e),
  });
}

/** Exactly what left the server; asked for only when somebody wants to read it. */
export function useSent(id: number, enabled: boolean) {
  return useQuery({
    queryKey: ['assessments', id, 'sent'],
    queryFn: () => unwrap(api.GET('/api/v1/ops/assessments/{assessment_id}/sent', { params: { path: { assessment_id: id } } })),
    enabled,
    retry: (n, e) => retryRefused(n, e),
  });
}

function useAgain() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: ['assessments'] });
    void client.invalidateQueries({ queryKey: ['assist'] });
  };
}

export function useAssess() {
  const client = useQueryClient();
  const again = useAgain();
  // the answer to the click stands in the list at once, in place of the older one of the same problem
  const put = (a: Assessment) =>
    client.setQueryData<{ items: Assessment[] }>(['assessments', 'open'], (old) => ({
      items: [a, ...(old?.items ?? []).filter((o) => o.id !== a.id && !(a.about !== 'alert' && o.about === a.about && o.machine === a.machine && o.key === a.key))],
    }));
  return useMutation({ onSuccess: put, mutationFn: (body: Asked) => unwrap(api.POST('/api/v1/ops/assessments', { body: body as Schemas['AssessmentRequest'] })) as Promise<Assessment>, onSettled: again });
}

export function useJudge(id: number) {
  const again = useAgain();
  return useMutation({
    mutationFn: (body: Said) => unwrap(api.PUT('/api/v1/ops/assessments/{assessment_id}/verdict', { params: { path: { assessment_id: id } }, body })),
    onSettled: again,
  });
}
