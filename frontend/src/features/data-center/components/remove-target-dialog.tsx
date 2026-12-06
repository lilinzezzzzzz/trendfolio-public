import { Modal } from '@douyinfe/semi-ui';

import type { ResearchTarget } from '@/api/types';
import { Failure } from '@/components/query-state';

export function RemoveTargetDialog({
  target,
  pending,
  error,
  onClose,
  onConfirm,
  afterClose,
}: {
  target: ResearchTarget | undefined;
  pending: boolean;
  error: Error | null;
  onClose: () => void;
  onConfirm: () => void;
  afterClose: () => void;
}) {
  return (
    <Modal
      title="移出观察列表"
      centered
      width="min(440px, calc(100vw - 32px))"
      visible={!!target}
      onCancel={() => {
        if (!pending) onClose();
      }}
      onOk={() => {
        if (target && !pending) onConfirm();
      }}
      okType="danger"
      okText={pending ? '正在移出…' : '确认移出'}
      okButtonProps={{ 'aria-label': '确认移出', disabled: pending }}
      cancelButtonProps={{ disabled: pending }}
      confirmLoading={pending}
      closable={false}
      closeOnEsc={!pending}
      maskClosable={false}
      afterClose={afterClose}
    >
      <div className="form-fields">
        <p>
          确认移出 {target?.symbol} · {target?.name}
          ？已有行情和研究记录会保留，之后可重新添加。
        </p>
        {error && <Failure error={error} />}
      </div>
    </Modal>
  );
}
