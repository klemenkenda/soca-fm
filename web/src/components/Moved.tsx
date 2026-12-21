import { Navigate, useLocation } from 'react-router';

/** An address that a page had before; its settings (a wall's `kiosk`, `cycle`, the layer of the map) go along. */
export function Moved({ to }: { to: string }) {
  return <Navigate to={to + useLocation().search} replace />;
}
