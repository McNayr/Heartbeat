import { Navigate, useLocation } from 'react-router'
import { movedTo } from '../../lib/urlState'

/** An old address: goes to where its screen is now, with its whole query. Replaces it, so Back does not bounce. */
export function Redirect() {
  const { pathname, search } = useLocation()
  return <Navigate to={movedTo(pathname, search) ?? '/'} replace />
}
