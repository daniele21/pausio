// Stepper: a horizontal list of steps on wide screens, a compact menu
// («Tagli · 3 di 6 ▾») on narrow ones. State is always text + icon.
import { useSyncExternalStore, type ReactNode } from 'react';
import { Icon, type IconName } from './icons';
import { Menu } from './overlays';

export type StepState = 'done' | 'attention' | 'waiting' | 'empty' | 'current';

export interface StepperItem {
  key: string;
  label: string;
  count?: number;
  state: StepState;
  /** Spoken/visible explanation of the state, e.g. «da valutare». */
  stateLabel: string;
}

const STATE_ICON: Record<StepState, IconName | null> = {
  done: 'check',
  attention: null,
  waiting: 'hourglass',
  empty: null,
  current: null,
};

export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => {};
      const mql = window.matchMedia(query);
      mql.addEventListener('change', onChange);
      return () => mql.removeEventListener('change', onChange);
    },
    () => (typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : false),
    () => false,
  );
}

export function Stepper({
  items,
  current,
  onSelect,
  extra,
  compactExtraItems,
}: {
  items: StepperItem[];
  current: string;
  onSelect: (key: string) => void;
  extra?: ReactNode;
  compactExtraItems?: { key: string; label: string; icon?: IconName; onSelect: () => void }[];
}) {
  const compact = useMediaQuery('(max-width: 720px)');
  const index = Math.max(0, items.findIndex((item) => item.key === current));
  const active = items[index];

  if (compact) {
    return (
      <nav className="ps-stepper ps-stepper--compact" aria-label="Step del progetto">
        <Menu
          label="Vai a uno step"
          align="start"
          className="ps-stepper__menu"
          trigger={(props) => (
            <button {...props} type="button" className="ps-stepper__compact-trigger">
              <span className="ps-stepper__compact-label">
                <strong>{active?.label}</strong>
                <span className="ps-muted ps-num">
                  {' · '}
                  {index + 1} di {items.length}
                </span>
              </span>
              <span className="ps-stepper__compact-state">{active?.stateLabel}</span>
              <Icon name="chevron-down" size={18} />
            </button>
          )}
          items={[
            ...items.map((item, i) => ({
              key: item.key,
              current: item.key === current,
              icon: STATE_ICON[item.state] ?? undefined,
              label: (
                <span className="ps-num">
                  {i + 1}. {item.label}
                  {item.count !== undefined && item.count > 0 ? ` · ${item.count}` : ''}
                </span>
              ),
              description: item.stateLabel,
              onSelect: () => onSelect(item.key),
            })),
            ...(compactExtraItems ?? []).map((extraItem) => ({
              key: extraItem.key,
              label: extraItem.label,
              icon: extraItem.icon,
              onSelect: extraItem.onSelect,
            })),
          ]}
        />
      </nav>
    );
  }

  return (
    <nav className="ps-stepper" aria-label="Step del progetto">
      <ol className="ps-stepper__list">
        {items.map((item, i) => {
          const isCurrent = item.key === current;
          const icon = STATE_ICON[item.state];
          return (
            <li key={item.key} className="ps-stepper__item">
              <button
                type="button"
                className={['ps-stepper__step', `is-${item.state}`, isCurrent ? 'is-current' : ''].join(' ')}
                aria-current={isCurrent ? 'step' : undefined}
                aria-label={`${i + 1}. ${item.label}${item.count ? `, ${item.count}` : ''}: ${item.stateLabel}`}
                onClick={() => onSelect(item.key)}
              >
                <span className="ps-stepper__marker" aria-hidden="true">
                  {icon ? <Icon name={icon} size={13} /> : item.state === 'attention' ? <span className="ps-stepper__dot" /> : null}
                </span>
                <span className="ps-stepper__label">{item.label}</span>
                {item.count !== undefined && item.count > 0 && (
                  <span className="ps-stepper__count ps-num" aria-hidden="true">
                    {item.count}
                  </span>
                )}
              </button>
            </li>
          );
        })}
      </ol>
      {extra && <div className="ps-stepper__extra">{extra}</div>}
    </nav>
  );
}
