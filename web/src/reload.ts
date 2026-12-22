// After an update of the site the parts an open page has not loaded yet are gone: their names carry the
// build. The page is then loaded again, which brings the new build. Once in half a minute at most, so that
// a part that is really missing shows its error and not a page that reloads for ever.
const KEY = 'soca-reloaded-at';
const PAUSE_MS = 30_000;

export function reloadAfterUpdate(reload: () => void = () => window.location.reload()): void {
  window.addEventListener('vite:preloadError', () => {
    if (Date.now() - Number(sessionStorage.getItem(KEY) ?? 0) < PAUSE_MS) return;
    sessionStorage.setItem(KEY, String(Date.now()));
    reload();
  });
}
