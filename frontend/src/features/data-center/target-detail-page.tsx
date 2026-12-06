import { Button, Select, Tabs, TabPane } from '@douyinfe/semi-ui';
import { lazy, Suspense, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { IconRefresh } from '@douyinfe/semi-icons';

import { researchQueries } from '@/api/research';
import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { Failure, Loading } from '@/components/query-state';
import { SyncRunHistory } from '@/features/data-center/components/sync-run-history';
import { TargetMaterials } from '@/features/data-center/components/target-materials';
import { useMaterialUpdate } from '@/features/data-center/use-material-update';

const TrendDetail = lazy(() => import('@/features/trends/components/trend-detail'));

export default function TargetDetailPage() {
  const { symbol = '' } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'materials' ? 'materials' : 'trend';
  const materialsLabel = useRef<HTMLSpanElement>(null);
  function selectTab(value: string) {
    const next = new URLSearchParams(params);
    if (value === 'materials') next.set('tab', 'materials');
    else next.delete('tab');
    setParams(next, { replace: true, state: location.state, preventScrollReset: true });
  }
  const valid = /^\d{6}$/.test(symbol);
  // 滚动恢复以原列表地址为键，返回时沿用原查询字符串。
  const listSearch =
    typeof location.state?.listSearch === 'string' && location.state.listSearch.startsWith('?')
      ? location.state.listSearch
      : '';
  const targets = useQuery({ ...researchQueries.targets, enabled: valid });
  const rows = targets.data ?? [];
  const target = rows.find((row) => row.symbol === symbol);
  const inventory = useQuery({ ...researchQueries.materials, enabled: !!target });
  const update = useMaterialUpdate();
  const material = inventory.data?.materials.find((row) => row.symbol === symbol);
  const feedback = update.feedback[symbol];
  const showTarget = valid && !!target && !targets.error;
  const current = !valid
    ? '标的地址无效'
    : target
      ? `${target.symbol} · ${target.name}`
      : targets.isPending || targets.error
        ? '标的详情'
        : '标的不在观察列表中';
  return (
    <div className="page-stack">
      <header className="page-toolbar">
        {showTarget && <h1 className="sr-only">{current}</h1>}
        <div className="inline-controls">
          <Breadcrumbs parents={[{ label: '标的中心', to: `/${listSearch}` }]} current={current} />
          {showTarget && (
            <p className="secondary-text small-text">
              前复权日线截至{' '}
              {material?.qfq.last_date ??
                (inventory.isPending ? '读取中' : inventory.error ? '待核实' : '暂无日线')}
            </p>
          )}
        </div>
        {showTarget && (
          <div className="target-actions">
            <span id="target-picker-label" className="sr-only">
              研究标的
            </span>
            <Select
              aria-labelledby="target-picker-label"
              className="target-select"
              value={symbol}
              optionList={rows.map((row) => ({
                value: row.symbol,
                label: `${row.symbol} · ${row.name}`,
                showTick: false,
              }))}
              onChange={(value) => {
                if (typeof value === 'string')
                  void navigate(`/targets/${value}${location.search}`, { state: location.state });
              }}
            />
            <Button
              theme="solid"
              icon={
                <IconRefresh
                  aria-hidden
                  className={update.mutation.isPending ? 'is-spinning' : undefined}
                />
              }
              disabled={update.mutation.isPending}
              onClick={() => update.mutation.mutate(symbol)}
            >
              {update.mutation.isPending ? '正在更新…' : '更新行情'}
            </Button>
          </div>
        )}
      </header>
      {!valid ? (
        <>
          <h1 className="sr-only">{current}</h1>
          <p>ETF 代码应为六位数字。</p>
        </>
      ) : targets.isPending ? (
        <Loading />
      ) : targets.error ? (
        <Failure
          error={targets.error}
          onRetry={() => void targets.refetch()}
          retrying={targets.isFetching}
          retryLabel="重试读取标的"
        />
      ) : !target ? (
        <>
          <h1 className="sr-only">{current}</h1>
          <p>{symbol} 尚未添加或已移出观察列表。已有行情和研究记录仍保留，可返回列表重新添加。</p>
        </>
      ) : (
        <>
          {feedback && <Feedback tone={feedback.type} title={feedback.text} />}
          <Tabs
            activeKey={tab}
            onChange={selectTab}
            keepDOM={false}
            preventScroll
            className="content-tabs"
          >
            <TabPane itemKey="trend" tab="趋势与预测">
              <Suspense fallback={<Loading />}>
                <TrendDetail
                  key={symbol}
                  symbol={symbol}
                  onShowMaterials={() => {
                    materialsLabel.current?.closest<HTMLElement>('[role="tab"]')?.focus();
                    selectTab('materials');
                  }}
                />
              </Suspense>
            </TabPane>
            <TabPane itemKey="materials" tab={<span ref={materialsLabel}>行情资料</span>}>
              <div className="page-stack">
                {inventory.isPending ? (
                  <Loading />
                ) : inventory.error ? (
                  <div className="content-stack">
                    <Failure error={inventory.error} />
                    <Button theme="outline" onClick={() => void inventory.refetch()}>
                      重新读取资料状态
                    </Button>
                  </div>
                ) : (
                  inventory.data && (
                    <TargetMaterials material={material} inventory={inventory.data} />
                  )
                )}
                <SyncRunHistory symbol={symbol} />
              </div>
            </TabPane>
          </Tabs>
        </>
      )}
    </div>
  );
}
