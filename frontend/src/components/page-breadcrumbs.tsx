import { Breadcrumb } from '@douyinfe/semi-ui';
import { Link } from 'react-router-dom';

import styles from './page-breadcrumbs.module.css';

export function Breadcrumbs({
  parents = [],
  current,
}: {
  parents?: { to: string; label: string }[];
  current: string;
}) {
  return (
    <Breadcrumb
      aria-label="面包屑"
      className={`page-breadcrumbs ${styles.breadcrumbs}`}
      showTooltip={false}
    >
      {parents.map(({ to, label }) => (
        <Breadcrumb.Item key={to} noLink>
          <Link to={to}>{label}</Link>
        </Breadcrumb.Item>
      ))}
      <Breadcrumb.Item noLink>
        <span>{current}</span>
      </Breadcrumb.Item>
    </Breadcrumb>
  );
}
