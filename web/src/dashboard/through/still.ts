// Whether the reader asked for less motion.
import { useEffect, useState } from 'react';

export function useStill() {
  const [still, set] = useState(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false);
  useEffect(() => {
    const q = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!q?.addEventListener) return;
    const hear = () => set(q.matches);
    q.addEventListener('change', hear);
    return () => q.removeEventListener('change', hear);
  }, []);
  return still;
}
