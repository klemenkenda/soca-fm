// The name of the page on the tab of the browser, in its history and in bookmarks.
import { useEffect } from 'react';

const SITE = 'SOCA-DT';

export function TabName({ name }: { name: string | null | undefined }) {
  useEffect(() => {
    document.title = name ? `${name} · ${SITE}` : SITE;
    // a page whose name is still to come must not carry that of the page before it
    return () => {
      document.title = SITE;
    };
  }, [name]);
  return null;
}
