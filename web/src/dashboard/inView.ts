// Whether an element has come into view once: what lies below the fold is fetched when the reader gets there.
import { useEffect, useRef, useState } from 'react';

export function useSeen<T extends Element>() {
  const ref = useRef<T>(null);
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    const view = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setSeen(true), {
      rootMargin: '100px',
    });
    const all = () => setSeen(true); // on paper there is no scrolling
    view.observe(el);
    window.addEventListener('beforeprint', all);
    return () => {
      view.disconnect();
      window.removeEventListener('beforeprint', all);
    };
  }, [seen]);
  return { ref, seen };
}
