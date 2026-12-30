// The links of the application. They are those of the router, until a page is shown within another place of the site,
// such as the portal of a municipality: there `/entities/5` leads to that place's own page of the same thing, where it
// has one, and a page keeps its links as they are written. Everything links through here; the linter sees to it.
import { createContext, useCallback, useContext, type ComponentProps, type ReactNode } from 'react';
import {
  Link as RouterLink,
  matchPath,
  NavLink as RouterNavLink,
  useNavigate,
  type NavigateFunction,
  type NavigateOptions,
  type To,
} from 'react-router';

export interface Place {
  /** Where it begins, such as `/org/example`. */
  root: string;
  /** The pages it has, written as in a route: `entities/:id`; '' is its first page. */
  paths: string[];
  /** Pages of the site that it neither has nor leads to: a link to one is shown as its words alone. */
  closed?: string[];
}

const PlaceContext = createContext<Place | null>(null);

/** Everything inside links to the pages of this place. */
export function Within({ children, ...place }: Place & { children: ReactNode }) {
  return <PlaceContext value={place}>{children}</PlaceContext>;
}

const listed = (paths: string[] | undefined, path: string) => !!paths?.some((p) => matchPath(`/${p}`, path));

/** Where a link leads from within a place; null where it leads nowhere. */
export function leads(place: Place | null, to: To): To | null {
  const written = typeof to === 'string' ? to : (to.pathname ?? '');
  // an address on this site, from its root: not `?page=2`, not `//elsewhere`
  if (!place || !/^\/(?!\/)/.test(written)) return to;
  const [path = '/'] = written.split(/[?#]/);
  if (listed(place.closed, path)) return null;
  if (!listed(place.paths, path)) return to;
  const inside = (place.root + written).replace(/\/(?=$|[?#])/, '');
  return typeof to === 'string' ? inside : { ...to, pathname: inside };
}

export function Link({ to, ...rest }: ComponentProps<typeof RouterLink>) {
  const target = leads(useContext(PlaceContext), to);
  if (target === null) return <span className={rest.className}>{rest.children}</span>;
  return <RouterLink to={target} {...rest} />;
}

/** For a navigation: what leads nowhere here is not in it. */
export function NavLink({ to, ...rest }: ComponentProps<typeof RouterNavLink>) {
  const target = leads(useContext(PlaceContext), to);
  return target === null ? null : <RouterNavLink to={target} {...rest} />;
}

/** For words drawn outside React, as in the popup of a map: a link where this place has the page, else the words alone. */
export function useDrawnLink(): (to: string, words: string) => Node {
  const place = useContext(PlaceContext);
  const navigate = useNavigate();
  return useCallback(
    (to, words) => {
      const inside = place && listed(place.paths, to.split(/[?#]/)[0]!) ? leads(place, to) : null;
      if (typeof inside !== 'string') return document.createTextNode(words);
      const a = document.createElement('a');
      a.href = inside;
      a.textContent = words; // from the data: text, never HTML
      a.addEventListener('click', (e) => {
        if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        void navigate(inside);
      });
      return a;
    },
    [place, navigate],
  );
}

/** `useNavigate` of the router, to the pages of this place. */
export function useGo(): NavigateFunction {
  const place = useContext(PlaceContext);
  const navigate = useNavigate();
  return useCallback(
    (to: To | number, options?: NavigateOptions) => {
      if (typeof to === 'number') return navigate(to);
      const target = leads(place, to);
      return target === null ? undefined : navigate(target, options);
    },
    [place, navigate],
  );
}
