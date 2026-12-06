import { Button, Input } from '@douyinfe/semi-ui';
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useLocation, useSearchParams } from 'react-router-dom';
import { IconRefresh, IconSearch } from '@douyinfe/semi-icons';

import { researchQueries, removeResearchTarget, invalidateResearchData } from '@/api/research';
import type { ResearchTarget } from '@/api/types';
import { DataTable } from '@/components/data-table';
import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { Failure } from '@/components/query-state';
import { AddTargetDialog } from '@/features/data-center/components/add-target-dialog';
import { MaterialState } from '@/features/data-center/components/material-state';
import { RemoveTargetDialog } from '@/features/data-center/components/remove-target-dialog';
import { useMaterialUpdate } from '@/features/data-center/use-material-update';
import { marketTimestamp } from '@/lib/format';

export default function TargetListPage() {
  const [params] = useSearchParams();
  const symbol = params.get('symbol');
  return symbol && /^\d{6}$/.test(symbol) ? (
    <Navigate replace to={`/targets/${symbol}`} />
  ) : (
    <TargetList />
  );
}

function TargetList() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const search = params.get('q') ?? '';
  const [notice, setNotice] = useState('');
  const [removing, setRemoving] = useState<ResearchTarget>();
  const searchInput = useRef<HTMLInputElement>(null);
  const removeTrigger = useRef<HTMLButtonElement>(null);
  const cache = useQueryClient();
  const targets = useQuery(researchQueries.targets);
  const inventory = useQuery(researchQueries.materials);
  const update = useMaterialUpdate();
  const remove = useMutation({
    mutationFn: removeResearchTarget,
    onSuccess: async (result, symbol) => {
      await invalidateResearchData(cache);
      setRemoving(undefined);
      setNotice(
        `已从观察列表移出 ${symbol}，已有行情和研究记录保留${result.context_warning ? `。${result.context_warning}` : ''}`,
      );
    },
  });
  const rows = (targets.data ?? []).filter((row) =>
    `${row.symbol} ${row.name}`.toLowerCase().includes(search.toLowerCase()),
  );
  const materials = new Map(inventory.data?.materials.map((row) => [row.symbol, row]));
  return (
    <div className="page-stack">
      <header className="page-toolbar">
        <h1 className="sr-only">标的中心</h1>
        <Breadcrumbs current="标的中心" />
        <div className="target-list-controls">
          <search>
            <Input
              ref={searchInput}
              type="search"
              prefix={<IconSearch aria-hidden />}
              aria-label="搜索研究标的"
              placeholder="搜索名称或代码…"
              name="q"
              value={search}
              onChange={(value) => {
                // 输入值由 URL 驱动；同步导航，避免过渡期间旧值覆盖连续键入。
                setParams(value ? { q: value } : {}, {
                  replace: true,
                  preventScrollReset: true,
                  flushSync: true,
                });
              }}
            />
          </search>
          <AddTargetDialog
            disabled={
              !targets.data || !!targets.error || update.mutation.isPending || remove.isPending
            }
            onAdded={(target) => setNotice(`已添加 ${target.name}（${target.symbol}）`)}
          />
        </div>
      </header>
      {notice && <Feedback tone="success" title={notice} />}
      {inventory.error ? (
        <Failure
          error={inventory.error}
          onRetry={() => void inventory.refetch()}
          retryLabel="重试读取资料"
          retrying={inventory.isFetching}
        />
      ) : (
        inventory.data && (
          <div className="metadata">
            <span>{inventory.data.calendar_warning ? '日历待核实' : '日历可用'}</span>
            <span>最近应完成交易日：{inventory.data.expected_session ?? '无法确认'}</span>
            {inventory.data.calendar_warning && (
              <span className="warning-text">{inventory.data.calendar_warning}</span>
            )}
          </div>
        )
      )}
      {targets.error ? (
        <Failure
          error={targets.error}
          onRetry={() => void targets.refetch()}
          retryLabel="重试读取标的"
          retrying={targets.isFetching}
        />
      ) : (
        <DataTable
          label="ETF 观察列表"
          rows={rows}
          rowKey="symbol"
          loading={targets.isPending}
          empty={search ? '没有匹配的研究标的' : '尚无研究标的，点击 + 添加 ETF。'}
          page={Number(params.get('page') ?? 1)}
          onPageChange={(page) =>
            setParams((current) => {
              const next = new URLSearchParams(current);
              if (page > 1) next.set('page', String(page));
              else next.delete('page');
              return next;
            })
          }
          columns={[
            {
              title: '研究标的',
              rowHeader: true,
              cell: (row) => (
                <Link
                  to={`/targets/${row.symbol}`}
                  state={{ listSearch: location.search }}
                  className="target-link"
                >
                  <strong>{row.symbol}</strong>
                  <span className="cell-note">{row.name}</span>
                </Link>
              ),
            },
            {
              title: '行情截至',
              cell: (row) => (
                <span>
                  {materials.get(row.symbol)?.qfq.last_date ??
                    (inventory.isPending ? '读取中' : inventory.error ? '待核实' : '暂无日线')}
                  <span className="cell-note">前复权日线</span>
                </span>
              ),
            },
            {
              title: '数据状态',
              cell: (row) => (
                <div className="cell-stack">
                  <MaterialState material={materials.get(row.symbol)} />
                  {update.feedback[row.symbol] && (
                    <div
                      role={update.feedback[row.symbol]?.type === 'error' ? 'alert' : 'status'}
                      className="row-feedback"
                    >
                      {update.feedback[row.symbol]?.text}
                    </div>
                  )}
                </div>
              ),
            },
            {
              title: '采集时间',
              cell: (row) => (
                <span className="meta">
                  {materials.has(row.symbol)
                    ? marketTimestamp(materials.get(row.symbol)?.qfq.fetched_at)
                    : inventory.isPending
                      ? '读取中'
                      : '待核实'}
                </span>
              ),
            },
            {
              title: '操作',
              cell: (row) => (
                <div className="row-actions">
                  <Button
                    theme="outline"
                    size="small"
                    icon={
                      <IconRefresh
                        aria-hidden
                        className={
                          update.mutation.isPending && update.mutation.variables === row.symbol
                            ? 'is-spinning'
                            : undefined
                        }
                      />
                    }
                    aria-label={`更新 ${row.symbol}`}
                    disabled={update.mutation.isPending || remove.isPending}
                    onClick={() => update.mutation.mutate(row.symbol)}
                  >
                    更新
                  </Button>
                  <Button
                    theme="borderless"
                    size="small"
                    type="danger"
                    aria-label={`移出 ${row.symbol}`}
                    disabled={remove.isPending || update.mutation.isPending}
                    onClick={(event) => {
                      removeTrigger.current = event.currentTarget;
                      remove.reset();
                      setRemoving(row);
                    }}
                  >
                    移出
                  </Button>
                </div>
              ),
            },
          ]}
        />
      )}
      <RemoveTargetDialog
        target={removing}
        pending={remove.isPending}
        error={remove.error}
        onClose={() => setRemoving(undefined)}
        onConfirm={() => {
          if (removing) remove.mutate(removing.symbol);
        }}
        afterClose={() => {
          if (removeTrigger.current?.isConnected) removeTrigger.current.focus();
          else searchInput.current?.focus();
        }}
      />
    </div>
  );
}
