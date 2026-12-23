// A page that needs a role: nobody is sent to log in, somebody without the role is told so.
import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router';

import { useMe, type Role } from '../api/queries';
import { hasRole } from '../auth';
import { Answer, Forbidden } from '../components/states';

export function Guard({ least, children }: { least: Role; children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  return (
    <Answer query={me}>
      {(who) => {
        if (hasRole(who, least)) return <>{children}</>;
        if (who.anonymous) {
          const here = location.pathname + location.search + location.hash;
          return <Navigate to={`/login?next=${encodeURIComponent(here)}`} replace />;
        }
        return <Forbidden />;
      }}
    </Answer>
  );
}
