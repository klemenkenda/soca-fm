// The kinds of events in the reader's words, and the group each belongs to.
import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventTypes } from '../../api/queries';

export function useEventNames(lang: string) {
  const { t } = useTranslation();
  const types = useEventTypes(lang);
  const groupOf = useCallback(
    (code: string) => {
      let at = code;
      for (let i = 0; i < 4; i++) {
        const parent = types.data?.get(at)?.parent;
        if (!parent) break;
        at = parent;
      }
      return at;
    },
    [types.data],
  );
  const nameOf = useCallback(
    (code: string) => types.data?.get(code)?.name ?? t(`eventType.${code}`, { defaultValue: code.replace(/_/g, ' ') }),
    [types.data, t],
  );
  return { groupOf, nameOf };
}

/** All kinds but lightning, which comes in hundreds and would push the rest off a list, and the factories whose heat
 * satellites see almost every night. Null until they are known. */
export function useCalmTypes(): string[] | undefined | null {
  const { i18n } = useTranslation();
  const types = useEventTypes(i18n.language);
  if (types.isPending) return null;
  return types.data && [...types.data.values()].filter((x) => !x.parent && x.code !== 'lightning' && x.code !== 'satellite_heat_known').map((x) => x.code);
}
