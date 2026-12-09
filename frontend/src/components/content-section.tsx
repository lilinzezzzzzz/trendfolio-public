import type { ReactNode, ComponentProps } from 'react';

export function Section({
  title,
  actions,
  surface = 'plain',
  children,
  className,
  ...props
}: Omit<ComponentProps<'section'>, 'title'> & {
  title?: ReactNode;
  actions?: ReactNode;
  surface?: 'plain' | 'card';
}) {
  const classes = ['content-section', surface === 'card' && 'surface-card', className]
    .filter(Boolean)
    .join(' ');
  return (
    <section className={classes} {...props}>
      {(title || actions) && (
        <header className="section-heading">
          {typeof title === 'string' ? <h2>{title}</h2> : title}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}
