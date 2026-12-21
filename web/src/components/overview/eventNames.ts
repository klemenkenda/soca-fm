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
