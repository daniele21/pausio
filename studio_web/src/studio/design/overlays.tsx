// Modal overlays: Dialog, SideSheet (L2; full-screen on mobile), FullDrawer
// (L3 / Mappa) and Menu. One modal stack: focus trap, Esc closes only the top
// layer, background is made inert, focus returns to the opener on close.
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MutableRefObject,
  type ReactNode,
  type RefObject,
} from 'react';
import { createPortal } from 'react-dom';
import { Icon, type IconName } from './icons';
import { IconButton } from './primitives';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"]), video[controls]';

interface Layer {
  id: string;
  container: HTMLElement;
  inerted: Element[];
}

const stack: Layer[] = [];

export function isAnyModalOpen(): boolean {
  return stack.length > 0;
}

function pushLayer(id: string, container: HTMLElement) {
  const inerted: Element[] = [];
  for (const child of Array.from(document.body.children)) {
    if (child === container || child.contains(container)) continue;
    if (child.hasAttribute('data-toast-region')) continue;
    if (child.hasAttribute('inert')) continue;
    child.setAttribute('inert', '');
    child.setAttribute('aria-hidden', 'true');
    inerted.push(child);
  }
  stack.push({ id, container, inerted });
  document.body.classList.add('ps-scroll-locked');
}

function popLayer(id: string) {
  const index = stack.findIndex((layer) => layer.id === id);
  if (index < 0) return;
  const [layer] = stack.splice(index, 1);
  for (const el of layer.inerted) {
    el.removeAttribute('inert');
    el.removeAttribute('aria-hidden');
  }
  if (stack.length === 0) document.body.classList.remove('ps-scroll-locked');
}

function isTopLayer(id: string): boolean {
  return stack.length > 0 && stack[stack.length - 1].id === id;
}

function focusables(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => !el.hasAttribute('inert') && el.getAttribute('aria-hidden') !== 'true',
  );
}

/** Focus trap + Esc + return focus, shared by every modal surface. */
function useModalLayer(
  open: boolean,
  containerRef: RefObject<HTMLElement | null>,
  onClose: () => void,
  initialFocusRef?: RefObject<HTMLElement | null>,
) {
  const layerId = useId();
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useLayoutEffect(() => {
    if (!open) return;
    const container = containerRef.current;
    if (!container) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    pushLayer(layerId, container.parentElement ?? container);
    const target = initialFocusRef?.current ?? focusables(container)[0] ?? container;
    target.focus({ preventScroll: true });

    const onKeyDown = (event: KeyboardEvent) => {
      if (!isTopLayer(layerId)) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = focusables(container);
      if (items.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || !container.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !container.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      popLayer(layerId);
      if (opener && opener.isConnected) {
        opener.focus({ preventScroll: true });
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, layerId]);
}

export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  initialFocusRef,
  size = 'md',
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  initialFocusRef?: RefObject<HTMLElement | null>;
  size?: 'sm' | 'md';
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  useModalLayer(open, ref, onClose, initialFocusRef);
  if (!open) return null;
  return createPortal(
    <div className="ps-overlay ps-overlay--center">
      <div className="ps-scrim" onClick={onClose} aria-hidden="true" />
      <div
        ref={ref}
        className={`ps-dialog ps-dialog--${size}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        tabIndex={-1}
      >
        <header className="ps-dialog__header">
          <h2 id={titleId} className="ps-dialog__title">
            {title}
          </h2>
          <IconButton icon="close" label="Chiudi" onClick={onClose} />
        </header>
        {description && (
          <div id={descId} className="ps-dialog__description">
            {description}
          </div>
        )}
        <div className="ps-dialog__body">{children}</div>
        {footer && <footer className="ps-dialog__footer">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export function SideSheet({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  label,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  label: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // Focus the sheet itself: long content, the reader starts from the title.
  useModalLayer(open, ref, onClose, ref);
  if (!open) return null;
  return createPortal(
    <div className="ps-overlay ps-overlay--side">
      <div className="ps-scrim ps-scrim--light" onClick={onClose} aria-hidden="true" />
      <div ref={ref} className="ps-sheet" role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}>
        <header className="ps-sheet__header">
          <div className="ps-sheet__heading">
            <h2 className="ps-sheet__title">{title}</h2>
            {subtitle && <div className="ps-sheet__subtitle">{subtitle}</div>}
          </div>
          <IconButton icon="close" label="Chiudi il dettaglio" onClick={onClose} />
        </header>
        <div className="ps-sheet__body">{children}</div>
        {footer && <footer className="ps-sheet__footer">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export function FullDrawer({
  open,
  onClose,
  title,
  description,
  children,
  toolbar,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
  toolbar?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  useModalLayer(open, ref, onClose, closeRef);
  if (!open) return null;
  return createPortal(
    <div className="ps-overlay ps-overlay--full">
      <div ref={ref} className="ps-drawer" role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <header className="ps-drawer__header">
          <div className="ps-drawer__heading">
            <h2 id={titleId} className="ps-drawer__title">
              {title}
            </h2>
            {description && <div className="ps-drawer__description">{description}</div>}
          </div>
          {toolbar && <div className="ps-drawer__toolbar">{toolbar}</div>}
          <IconButton ref={closeRef} icon="close" label="Chiudi" onClick={onClose} />
        </header>
        <div className="ps-drawer__body">{children}</div>
      </div>
    </div>,
    document.body,
  );
}

export interface MenuItem {
  key: string;
  label: ReactNode;
  icon?: IconName;
  description?: ReactNode;
  onSelect?: () => void;
  disabled?: boolean;
  current?: boolean;
  tone?: 'danger';
  /** A switch item (role menuitemcheckbox): on/off state shown as text and a toggle. */
  checked?: boolean;
}

/** Disclosure-style menu: a button that opens a popover list (Esc/outside closes). */
export function Menu({
  trigger,
  label,
  items,
  header,
  align = 'end',
  className,
}: {
  trigger: (props: {
    ref: MutableRefObject<HTMLButtonElement | null>;
    onClick: () => void;
    'aria-expanded': boolean;
    'aria-haspopup': 'true';
    'aria-controls': string;
  }) => ReactNode;
  label: string;
  items: MenuItem[];
  header?: ReactNode;
  align?: 'start' | 'end';
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const id = useId();

  const close = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) triggerRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    const first = panelRef.current?.querySelector<HTMLElement>('[role="menuitem"]:not([disabled]), button:not([disabled])');
    first?.focus();
    const onPointer = (event: PointerEvent | MouseEvent) => {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        close(true);
      }
    };
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [open, close]);

  const onPanelKey = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && event.key !== 'Home' && event.key !== 'End') return;
    const items = Array.from(
      panelRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled]), [role="menuitemcheckbox"]:not([disabled])') ?? [],
    );
    if (items.length === 0) return;
    event.preventDefault();
    const index = items.indexOf(document.activeElement as HTMLElement);
    let next = 0;
    if (event.key === 'ArrowDown') next = index < 0 ? 0 : (index + 1) % items.length;
    if (event.key === 'ArrowUp') next = index <= 0 ? items.length - 1 : index - 1;
    if (event.key === 'End') next = items.length - 1;
    items[next].focus();
  };

  return (
    <div className={['ps-menu', className].filter(Boolean).join(' ')}>
      {trigger({
        ref: triggerRef,
        onClick: () => setOpen((v) => !v),
        'aria-expanded': open,
        'aria-haspopup': 'true',
        'aria-controls': id,
      })}
      {open && (
        <div
          ref={panelRef}
          id={id}
          className={`ps-menu__panel ps-menu__panel--${align}`}
          role="menu"
          aria-label={label}
          onKeyDown={onPanelKey}
        >
          {header && <div className="ps-menu__header">{header}</div>}
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              role={item.checked === undefined ? 'menuitem' : 'menuitemcheckbox'}
              aria-checked={item.checked === undefined ? undefined : item.checked}
              className={['ps-menu__item', item.current ? 'is-current' : '', item.tone === 'danger' ? 'is-danger' : ''].join(' ')}
              aria-current={item.current ? 'true' : undefined}
              disabled={item.disabled}
              onClick={() => {
                close(false);
                item.onSelect?.();
              }}
            >
              {item.icon && <Icon name={item.icon} size={18} />}
              <span className="ps-menu__item-text">
                <span className="ps-menu__item-label">{item.label}</span>
                {item.description && <span className="ps-menu__item-desc">{item.description}</span>}
              </span>
              {item.checked !== undefined && (
                <span className={['ps-menu__switch', item.checked ? 'is-on' : ''].join(' ')} aria-hidden="true">
                  <span className="ps-menu__switch-knob" />
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
