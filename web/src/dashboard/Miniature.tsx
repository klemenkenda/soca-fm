// A page in small, for its card: the page itself drawn on a screen of 1280 x 800 and scaled down. So the picture is
// never old, speaks the reader's language, and holds only what that reader may see. It is a picture: nothing in it can
// be clicked or read out. It is drawn when its card comes into view.
import { useEffect, useState, type CSSProperties, type ReactNode } from 'react';

import css from './gallery.module.css';
import { useSeen } from './inView';

export const SCREEN = { w: 1280, h: 800 };

export function Miniature({ children }: { children: ReactNode }) {
  const { ref: box, seen } = useSeen<HTMLDivElement>();
  const [scale, setScale] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const size = new ResizeObserver(() => setScale(el.clientWidth / SCREEN.w));
    size.observe(el);
    return () => size.disconnect();
  }, [box]);
  const screen = {
    width: SCREEN.w,
    height: SCREEN.h,
    transform: `scale(${scale})`,
    '--screen-w': `${SCREEN.w / 100}px`,
    '--screen-h': `${SCREEN.h / 100}px`,
  } as CSSProperties;
  return (
    <div ref={box} className={css.picture} aria-hidden="true">
      {seen && scale > 0 && (
        <div className={css.screen} style={screen} inert>
          {children}
        </div>
      )}
    </div>
  );
}
