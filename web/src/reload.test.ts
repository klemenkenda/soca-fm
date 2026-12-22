import { vi } from 'vitest';

import { reloadAfterUpdate } from './reload';

test('a part of the page that is gone loads the page again, once and not for ever', () => {
  sessionStorage.clear();
  const reload = vi.fn();
  reloadAfterUpdate(reload);
  window.dispatchEvent(new Event('vite:preloadError'));
  window.dispatchEvent(new Event('vite:preloadError'));
  expect(reload).toHaveBeenCalledTimes(1);
});
