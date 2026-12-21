// A page that needs a role: nobody is sent to log in (or to the page meant for visitors), somebody
// without the role is told so.
import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router';

import { useMe, type Role } from '../api/queries';
import { hasRole } from '../auth';
import { Answer, Forbidden } from '../components/states';

export function Guard({ least, visitor, children }: { least: Role; visitor?: string; children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  return (
    <Answer query={me}>
      {(who) => {
        if (hasRole(who, least)) return <>{children}</>;
        if (who.anonymous) {
          // the settings in the address (a wall's `kiosk`, `cycle`) go along
          if (visitor) return <Navigate to={visitor + location.search} replace />;
          const here = location.pathname + location.search;
          return <Navigate to={`/login?next=${encodeURIComponent(here)}`} replace />;
        }
        return <Forbidden />;
      }}
    </Answer>
  );
}
