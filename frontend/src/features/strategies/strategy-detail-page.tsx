import { useLocation, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { strategyQueries } from '@/api/strategies';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { Failure, Loading } from '@/components/query-state';
import { StrategyDocumentForm } from './strategy-document-form';

export default function StrategyDetailPage() {
  const { strategyId = '' } = useParams();
  const location = useLocation();
  const fresh = strategyId === 'new';
  const query = useQuery({
    ...strategyQueries.detail(strategyId),
    enabled: !fresh && !!strategyId,
  });
  const search = location.state?.listSearch;
  const listSearch = typeof search === 'string' && /^\?page=\d+$/.test(search) ? search : '';
  if (fresh)
    return <StrategyDocumentForm key="new" copy={location.state?.copy} listSearch={listSearch} />;
  if (query.data && !query.error) {
    return <StrategyDocumentForm key={strategyId} initial={query.data} listSearch={listSearch} />;
  }
  return (
    <div className="page-stack">
      <Breadcrumbs
        parents={[{ label: '策略中心', to: '/strategy' + listSearch }]}
        current="策略详情"
      />
      {query.error ? (
        <Failure error={query.error} onRetry={() => void query.refetch()} />
      ) : (
        <Loading />
      )}
    </div>
  );
}
