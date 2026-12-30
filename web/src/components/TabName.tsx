// The name of the page on the tab of the browser, in its history and in bookmarks.
import { createContext, useContext, useEffect } from 'react';

/** What a tab's name ends with: the site, and in the portal of an organisation its name as well. */
export const SiteName = createContext('SOCA-DT');

export function TabName({ name }: { name: string | null | undefined }) {
  const site = useContext(SiteName);
  useEffect(() => {
    document.title = name ? `${name} · ${site}` : site;
    // a page whose name is still to come must not carry that of the page before it
    return () => {
      document.title = site;
    };
  }, [name, site]);
  return null;
}
