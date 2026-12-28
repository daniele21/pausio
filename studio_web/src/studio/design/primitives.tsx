// Design-system primitives for Studio v3. Plain CSS (components.css) with the
// tokens of tokens.css; every control has hover, focus-visible, disabled and
// busy states and a text label (icons are decorative).
import {
  forwardRef,
  useId,
  useState,
  type ButtonHTMLAttributes,
  type HTMLAttributes,
  type ReactNode,
} from 'react';
import { Icon, type IconName } from './icons';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'keep' | 'danger' | 'quiet';
export type ButtonSize = 'md' | 'sm' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: IconName;
  iconAfter?: IconName;
  busy?: boolean;
  block?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', icon, iconAfter, busy = false, block = false, className, children, disabled, type, ...rest },
  ref,
) {
  const classes = ['ps-btn', `ps-btn--${variant}`, `ps-btn--${size}`];
  if (block) classes.push('ps-btn--block');
  if (busy) classes.push('is-busy');
  if (className) classes.push(className);
  return (
    <button
      ref={ref}
      type={type ?? 'button'}
      className={classes.join(' ')}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {busy ? <span className="ps-spinner" aria-hidden="true" /> : icon ? <Icon name={icon} size={size === 'sm' ? 16 : 18} /> : null}
      {children !== undefined && children !== null && <span className="ps-btn__label">{children}</span>}
      {iconAfter && !busy && <Icon name={iconAfter} size={size === 'sm' ? 16 : 18} />}
    </button>
  );
});

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName;
  label: string;
  variant?: 'ghost' | 'secondary';
  badge?: number;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { icon, label, variant = 'ghost', badge, className, type, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type ?? 'button'}
      className={['ps-iconbtn', `ps-iconbtn--${variant}`, className].filter(Boolean).join(' ')}
      aria-label={label}
      title={label}
      {...rest}
    >
      <Icon name={icon} size={20} />
      {badge !== undefined && badge > 0 && (
        <span className="ps-iconbtn__badge ps-num" aria-hidden="true">
          {badge}
        </span>
      )}
    </button>
  );
});

export type Tone = 'neutral' | 'accent' | 'keep' | 'warning' | 'danger' | 'info';

export function Badge({ tone = 'neutral', icon, children, className }: { tone?: Tone; icon?: IconName; children: ReactNode; className?: string }) {
  return (
    <span className={['ps-badge', `ps-badge--${tone}`, className].filter(Boolean).join(' ')}>
      {icon && <Icon name={icon} size={13} />}
      {children}
    </span>
  );
}

export function Chip({
  tone = 'neutral',
  icon,
  children,
  title,
  className,
}: {
  tone?: Tone;
  icon?: IconName;
  children: ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <span className={['ps-chip', `ps-chip--${tone}`, className].filter(Boolean).join(' ')} title={title}>
      {icon && <Icon name={icon} size={14} />}
      <span className="ps-chip__text">{children}</span>
    </span>
  );
}

export function Card({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={['ps-card', className].filter(Boolean).join(' ')} {...rest}>
      {children}
    </div>
  );
}

export function Disclosure({
  summary,
  meta,
  defaultOpen = false,
  open: controlledOpen,
  onToggle,
  children,
  className,
  level = 'section',
}: {
  summary: ReactNode;
  meta?: ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
  onToggle?: (open: boolean) => void;
  children: ReactNode;
  className?: string;
  level?: 'section' | 'inline';
}) {
  const [innerOpen, setInnerOpen] = useState(defaultOpen);
  const open = controlledOpen ?? innerOpen;
  const id = useId();
  return (
    <div className={['ps-disclosure', `ps-disclosure--${level}`, open ? 'is-open' : '', className].filter(Boolean).join(' ')}>
      <button
        type="button"
        className="ps-disclosure__toggle"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          const next = !open;
          setInnerOpen(next);
          onToggle?.(next);
        }}
      >
        <Icon name="chevron-right" size={16} className="ps-disclosure__chevron" />
        <span className="ps-disclosure__summary">{summary}</span>
        {meta !== undefined && <span className="ps-disclosure__meta">{meta}</span>}
      </button>
      <div id={id} className="ps-disclosure__body" hidden={!open}>
        {open ? children : null}
      </div>
    </div>
  );
}

export function StickyActionBar({ summary, children, label }: { summary?: ReactNode; children: ReactNode; label: string }) {
  return (
    <div className="ps-actionbar" role="region" aria-label={label}>
      <div className="ps-actionbar__inner">
        {summary !== undefined && <div className="ps-actionbar__summary">{summary}</div>}
        <div className="ps-actionbar__actions">{children}</div>
      </div>
    </div>
  );
}

export function EmptyState({
  icon = 'film',
  title,
  children,
  actions,
}: {
  icon?: IconName;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="ps-empty">
      <span className="ps-empty__icon">
        <Icon name={icon} size={26} />
      </span>
      <h2 className="ps-empty__title">{title}</h2>
      {children && <div className="ps-empty__text">{children}</div>}
      {actions && <div className="ps-empty__actions">{actions}</div>}
    </div>
  );
}

export function StatusBanner({
  tone = 'info',
  icon,
  title,
  children,
  actions,
  live = false,
  className,
}: {
  tone?: Tone;
  icon?: IconName;
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
  live?: boolean;
  className?: string;
}) {
  const defaultIcon: IconName = tone === 'danger' || tone === 'warning' ? 'alert' : tone === 'keep' ? 'check' : 'info';
  return (
    <div
      className={['ps-banner', `ps-banner--${tone}`, className].filter(Boolean).join(' ')}
      role={tone === 'danger' ? 'alert' : live ? 'status' : undefined}
    >
      <span className="ps-banner__icon">
        <Icon name={icon ?? defaultIcon} size={20} />
      </span>
      <div className="ps-banner__body">
        <div className="ps-banner__title">{title}</div>
        {children && <div className="ps-banner__text">{children}</div>}
        {actions && <div className="ps-banner__actions">{actions}</div>}
      </div>
    </div>
  );
}

export function ProgressBar({ value, max = 1, label }: { value?: number | null; max?: number; label: string }) {
  const indeterminate = value === undefined || value === null;
  const pct = indeterminate ? 0 : Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div
      className={['ps-progress', indeterminate ? 'is-indeterminate' : ''].join(' ')}
      role="progressbar"
      aria-label={label}
      aria-valuemin={indeterminate ? undefined : 0}
      aria-valuemax={indeterminate ? undefined : max}
      aria-valuenow={indeterminate ? undefined : value}
    >
      <span className="ps-progress__fill" style={indeterminate ? undefined : { width: `${pct}%` }} />
    </div>
  );
}

export function Skeleton({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={['ps-skeleton', className].filter(Boolean).join(' ')} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="ps-skeleton__line" style={{ width: `${92 - i * 17}%` }} />
      ))}
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span className="ps-spinner-wrap" role="status">
      <span className="ps-spinner" aria-hidden="true" />
      <span className="ps-visually-hidden">{label}</span>
    </span>
  );
}

/** Segmented control (radio group semantics). */
export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; disabled?: boolean; hint?: string }[];
  onChange: (value: T) => void;
}) {
  const enabled = options.filter((opt) => !opt.disabled);
  const move = (delta: number) => {
    const index = enabled.findIndex((opt) => opt.value === value);
    const next = enabled[(index + delta + enabled.length) % enabled.length];
    if (next) onChange(next.value);
  };
  return (
    <div
      className="ps-segmented"
      role="radiogroup"
      aria-label={label}
      onKeyDown={(event) => {
        const group = event.currentTarget;
        const refocus = () =>
          window.requestAnimationFrame(() => group.querySelector<HTMLElement>('[aria-checked="true"]')?.focus());
        if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
          event.preventDefault();
          move(1);
          refocus();
        } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
          event.preventDefault();
          move(-1);
          refocus();
        }
      }}
    >
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={value === opt.value}
          tabIndex={value === opt.value ? 0 : -1}
          className={value === opt.value ? 'is-active' : ''}
          disabled={opt.disabled}
          title={opt.hint}
          onClick={() => onChange(opt.value)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}
