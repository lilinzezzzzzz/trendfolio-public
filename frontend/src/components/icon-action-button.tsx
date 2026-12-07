import { Button } from '@douyinfe/semi-ui';
import type {
  AriaAttributes,
  ComponentProps,
  CSSProperties,
  MouseEventHandler,
  ReactElement,
  ReactNode,
} from 'react';
import { Link } from 'react-router-dom';

import { IconActionTooltip } from '@/components/icon-action-tooltip';

import styles from './icon-action-button.module.css';

export type IconActionAppearance = Pick<
  NonNullable<ComponentProps<typeof Button>>,
  'type' | 'size' | 'theme' | 'className' | 'style'
>;

type IconActionButtonProps = IconActionAppearance & { label: string; icon: ReactNode } & (
    | {
        onClick: MouseEventHandler<HTMLButtonElement>;
        busy?: boolean;
        disabled?: boolean;
        to?: never;
        href?: never;
        state?: never;
      }
    | { to: string; state?: unknown; href?: never }
    | { href: string; to?: never; state?: never }
  );

export function IconActionButton(props: IconActionButtonProps) {
  const {
    label,
    icon,
    size = 'default',
    type = 'tertiary',
    theme = 'light',
    className,
    style,
  } = props;
  const controlClass = className ? `${styles.control} ${className}` : styles.control;
  const controlStyle: CSSProperties & { '--icon-action-border': string } = {
    '--icon-action-border': `var(--semi-color-${type})`,
    ...style,
  };
  let control: ReactElement<AriaAttributes>;

  if (props.to !== undefined || props.href !== undefined) {
    // 导航使用原生链接，与 Semi Button 共用同一套尺寸和配色。
    const linkProps = {
      className: [
        controlClass,
        'semi-button',
        'semi-button-with-icon',
        'semi-button-with-icon-only',
        `semi-button-${type}`,
        `semi-button-${theme}`,
        size !== 'default' && `semi-button-size-${size}`,
      ]
        .filter(Boolean)
        .join(' '),
      style: controlStyle,
      children: <span className="semi-button-content">{icon}</span>,
    };
    control =
      props.to === undefined ? (
        <a href={props.href} {...linkProps} />
      ) : (
        <Link to={props.to} state={props.state} {...linkProps} />
      );
  } else {
    control = (
      <Button
        className={controlClass}
        style={controlStyle}
        theme={theme}
        type={type}
        size={size}
        aria-busy={props.busy}
        disabled={props.disabled}
        icon={icon}
        onClick={props.onClick}
      />
    );
  }

  return <IconActionTooltip label={label}>{control}</IconActionTooltip>;
}
