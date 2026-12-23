// The application put together: routes from the table of pages, the store of answers, and the
// rule that a 401 from anywhere leads to the login page.
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { RouterProvider, type RouteObject } from 'react-router';

import { createQueryClient } from './api/queries';
import type { Page } from './pages';
import { Login } from './pages/Login';
import { LoginCode } from './pages/LoginCode';
import { NotFound } from './pages/NotFound';
import { Guard } from './shell/Guard';
import { Shell } from './shell/Shell';

export function routes(pages: Page[]): RouteObject[] {
  return [
    {
      path: '/',
      element: <Shell pages={pages} />,
      children: [
        ...pages.map((page) => {
          const element = page.least ? (
            <Guard least={page.least}>
              {page.element}
            </Guard>
          ) : (
            page.element
          );
          return page.path === '' ? { index: true, element } : { path: page.path, element };
        }),
        { path: 'login', element: <Login /> },
        { path: 'login/code', element: <LoginCode /> },
        { path: '*', element: <NotFound /> },
      ],
    },
  ];
}

/** What the router must be able to do for the application; the browser's and the tests' both can. */
export type AppRouter = Parameters<typeof RouterProvider>[0]['router'];

export function createApp(
  pages: Page[],
  createRouter: (routes: RouteObject[]) => AppRouter,
): {
  router: AppRouter;
  client: QueryClient;
  element: ReactNode;
} {
  const router = createRouter(routes(pages));
  const client = createQueryClient(() => {
    const { pathname, search, hash } = router.state.location;
    if (pathname === '/login' || pathname === '/login/code') return;
    void router.navigate(`/login?next=${encodeURIComponent(pathname + search + hash)}`);
  });
  const element = (
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
  return { router, client, element };
}
