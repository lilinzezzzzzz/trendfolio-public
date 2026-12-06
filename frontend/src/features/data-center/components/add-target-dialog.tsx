import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { IconPlus } from '@douyinfe/semi-icons';
import { Button, Input, Modal } from '@douyinfe/semi-ui';

import { addResearchTarget, invalidateResearchData } from '@/api/research';
import type { ResearchTarget } from '@/api/types';
import { Feedback } from '@/components/feedback-message';
import { IconActionTooltip } from '@/components/icon-action-tooltip';
import { Failure } from '@/components/query-state';
import styles from './add-target-dialog.module.css';

export function AddTargetDialog({
  disabled,
  onAdded,
}: {
  disabled: boolean;
  onAdded: (target: ResearchTarget) => void;
}) {
  const [symbol, setSymbol] = useState('');
  const [name, setName] = useState('');
  const [open, setOpen] = useState(false);
  const [warning, setWarning] = useState('');
  const cache = useQueryClient();
  const add = useMutation({
    mutationFn: addResearchTarget,
    onSuccess: async (result) => {
      await invalidateResearchData(cache);
      setOpen(false);
      setSymbol('');
      setName('');
      onAdded(result.target);
      setWarning(result.context_warning ?? '');
    },
  });

  function close() {
    if (!add.isPending) setOpen(false);
  }

  return (
    <>
      <IconActionTooltip label="添加 ETF">
        <Button
          theme="solid"
          icon={<IconPlus aria-hidden />}
          disabled={disabled}
          onClick={() => {
            add.reset();
            setOpen(true);
          }}
        />
      </IconActionTooltip>
      <Modal
        title="添加 ETF"
        className={styles.dialog}
        centered
        width="min(440px, calc(100vw - 32px))"
        visible={open}
        onCancel={close}
        maskClosable={false}
        closable={false}
        closeOnEsc={!add.isPending}
        footer={null}
      >
        <form
          className="form-fields"
          onSubmit={(event) => {
            event.preventDefault();
            if (!add.isPending) add.mutate({ symbol: symbol.trim(), name: name.trim() });
          }}
        >
          {add.error && <Failure error={add.error} />}
          <div className="field">
            <div className={styles.fieldHeading}>
              <label htmlFor="target-symbol">ETF代码</label>
              <span className={styles.hint} id="target-symbol-hint">
                6 位数字
              </span>
            </div>
            <Input
              id="target-symbol"
              name="symbol"
              size="large"
              placeholder="例如 510300"
              aria-describedby="target-symbol-hint"
              value={symbol}
              onChange={setSymbol}
              required
              pattern="[0-9]{6}"
              title="请输入6位证券代码"
              inputMode="numeric"
              maxLength={6}
              autoComplete="off"
              disabled={add.isPending}
            />
          </div>
          <div className="field">
            <label htmlFor="target-name">标的名称</label>
            <Input
              id="target-name"
              name="name"
              size="large"
              placeholder="例如 沪深 300 ETF"
              value={name}
              onChange={setName}
              required
              pattern=".*\S.*"
              title="请输入便于识别的名称"
              maxLength={50}
              disabled={add.isPending}
            />
          </div>
          <div className={`form-actions ${styles.actions}`}>
            <Button
              htmlType="button"
              type="tertiary"
              theme="outline"
              size="large"
              disabled={add.isPending}
              onClick={close}
            >
              取消
            </Button>
            <Button
              htmlType="submit"
              theme="solid"
              size="large"
              aria-label="确认添加"
              disabled={add.isPending}
            >
              {add.isPending ? '正在添加…' : '确认添加'}
            </Button>
          </div>
        </form>
      </Modal>
      {warning && <Feedback tone="warning" title={warning} />}
    </>
  );
}
