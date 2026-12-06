import { Navigate, useLocation, useParams } from 'react-router-dom';

export function LegacyTargetRoute() {
  const { symbol } = useParams();
  const { search, hash } = useLocation();
  if (!symbol) return <Navigate replace to={{ pathname: '/', search, hash }} />;

  const params = new URLSearchParams(search);
  params.set('tab', 'materials');
  return (
    <Navigate
      replace
      to={{ pathname: `/targets/${encodeURIComponent(symbol)}`, search: `?${params}`, hash }}
    />
  );
}
