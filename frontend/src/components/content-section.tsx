import type { ReactNode, ComponentProps } from 'react';

export function Section({
  title,
  actions,
  children,
  className,
  ...props
}: Omit<ComponentProps<'section'>, 'title'> & { title?: ReactNode; actions?: ReactNode }) {
  return (
    <section className={className ? `content-section ${className}` : 'content-section'} {...props}>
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
