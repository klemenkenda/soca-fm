// Logging in, one's own account, and for an admin the people and their groups.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, ApiError, unwrap, type Schemas } from './client';

export type User = Schemas['User'];
export type Group = Schemas['Group'];
export type NewUser = Schemas['NewUser'];
export type UserChange = Schemas['UserChange'];
export type Token = Schemas['Token'];
export type GrantClass = Schemas['GroupSource']['access_class'];

/** Why the API did not take a password, or another word it adds to a refusal. */
export function reasonOf(error: unknown): string | undefined {
  const reason = error instanceof ApiError ? (error.problem as { reason?: unknown } | undefined)?.reason : undefined;
  return typeof reason === 'string' ? reason : undefined;
}

export function useInvitation(enabled: boolean) {
  return useQuery({
    queryKey: ['invitation'],
    queryFn: () => unwrap(api.GET('/api/v1/auth/invitation')),
    enabled,
  });
}

export function usePasswordLogin() {
  return useMutation({
    mutationFn: (body: Schemas['PasswordLogin']) => unwrap(api.POST('/api/v1/auth/password/login', { body })),
  });
}

export function useAcceptInvitation() {
  return useMutation({
    mutationFn: (password: string) => unwrap(api.POST('/api/v1/auth/invitation', { body: { password } })),
  });
}

export function useSecondFactor() {
  return useQuery({
    queryKey: ['second-factor'],
    queryFn: () => unwrap(api.GET('/api/v1/auth/second-factor')),
    staleTime: Infinity,
    gcTime: 0, // it holds the key: nothing of it stays once the page is left
  });
}

export function useGiveCode() {
  return useMutation({
    mutationFn: (code: string) => unwrap(api.POST('/api/v1/auth/second-factor', { body: { code } })),
  });
}

export function useTurnCodeOff() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/auth/second-factor')),
    onSuccess: () => client.invalidateQueries({ queryKey: ['account'] }),
  });
}

export function useAccount() {
  return useQuery({ queryKey: ['account'], queryFn: () => unwrap(api.GET('/api/v1/auth/account')) });
}

export function useChangePassword() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas['PasswordChange']) => unwrap(api.POST('/api/v1/auth/password', { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: ['account'] }),
  });
}

/** Starts binding a Google or GitHub account to the caller's own; answers where to send the browser. */
export function useLinkProvider(next: string) {
  return useMutation({
    mutationFn: (provider: string) =>
      unwrap(api.POST('/api/v1/auth/link/{provider}', { params: { path: { provider }, query: { next } } })),
  });
}

// ---------------------------------------------------------------- one's own API tokens
export function useTokens() {
  return useQuery({ queryKey: ['tokens'], queryFn: () => unwrap(api.GET('/api/v1/auth/tokens')) });
}

export function useCreateToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas['NewToken']) => unwrap(api.POST('/api/v1/auth/tokens', { body })),
    gcTime: 0, // the answer holds the token: it is not kept once it is shown
    onSuccess: () => client.invalidateQueries({ queryKey: ['tokens'] }),
  });
}

export function useRevokeToken() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (token_id: number) =>
      unwrap(api.DELETE('/api/v1/auth/tokens/{token_id}', { params: { path: { token_id } } })),
    onSettled: () => client.invalidateQueries({ queryKey: ['tokens'] }),
  });
}

// ---------------------------------------------------------------- people and groups (admin)
export function usePeople() {
  return useQuery({ queryKey: ['people'], queryFn: () => unwrap(api.GET('/api/v1/auth/users')) });
}

export function useGroups() {
  return useQuery({ queryKey: ['groups'], queryFn: () => unwrap(api.GET('/api/v1/auth/groups')) });
}

/** A change of people or groups: both lists are asked for again, since each names the other. */
function useChange<A, R>(mutationFn: (what: A) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['people'] });
      void client.invalidateQueries({ queryKey: ['groups'] });
    },
  });
}

export const useInvite = () =>
  useChange((user_id: number) =>
    unwrap(api.POST('/api/v1/auth/users/{user_id}/invite', { params: { path: { user_id } } })),
  );

export const useCreatePerson = () => useChange((body: NewUser) => unwrap(api.POST('/api/v1/auth/users', { body })));

export const useChangePerson = () =>
  useChange(({ user_id, body }: { user_id: number; body: UserChange }) =>
    unwrap(api.PATCH('/api/v1/auth/users/{user_id}', { params: { path: { user_id } }, body })),
  );

export const useResetSecondFactor = () =>
  useChange((user_id: number) =>
    unwrap(api.DELETE('/api/v1/auth/users/{user_id}/second-factor', { params: { path: { user_id } } })),
  );

export const useSaveGroup = () =>
  useChange(async (group: { group_id?: number; name: string; description: string }): Promise<void> => {
    const { group_id, ...body } = group;
    if (group_id === undefined) await unwrap(api.POST('/api/v1/auth/groups', { body }));
    else await unwrap(api.PUT('/api/v1/auth/groups/{group_id}', { params: { path: { group_id } }, body }));
  });

export const useDeleteGroup = () =>
  useChange((group_id: number) =>
    unwrap(api.DELETE('/api/v1/auth/groups/{group_id}', { params: { path: { group_id } } })),
  );

export const useMembership = () =>
  useChange(({ group_id, user_id, member }: { group_id: number; user_id: number; member: boolean }) => {
    const params = { path: { group_id, user_id } };
    return member
      ? unwrap(api.PUT('/api/v1/auth/groups/{group_id}/members/{user_id}', { params }))
      : unwrap(api.DELETE('/api/v1/auth/groups/{group_id}/members/{user_id}', { params }));
  });

/** Opens a source to a group up to a class; without a class it is closed. */
export const useGroupSource = () =>
  useChange(({ group_id, source, upTo }: { group_id: number; source: string; upTo?: GrantClass }) =>
    upTo
      ? unwrap(api.PUT('/api/v1/auth/grants', { body: { group_id, source, access_class: upTo } }))
      : unwrap(api.DELETE('/api/v1/auth/grants', { params: { query: { group_id, source } } })),
  );
