// Toasts with an optional action («Annulla», «Mostra»). Rendered in a live
// region outside the modal stack so an undo stays reachable. Auto-dismiss
// pauses while the pointer or focus is inside the toast.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Icon } from './icons';

export interface ToastInput {
  message: ReactNode;
  tone?: 'neutral' | 'keep' | 'danger' | 'accent';
  action?: { label: string; onAction: () => void };
  durationMs?: number;
  id?: string;
}

interface ToastItem extends Required<Pick<ToastInput, 'message' | 'tone'>> {
  id: string;
  action?: ToastInput['action'];
  durationMs: number;
}

interface ToastApi {
  show: (toast: ToastInput) => string;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

let counter = 0;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const show = useCallback((toast: ToastInput) => {
    counter += 1;
    const id = toast.id ?? `t${counter}`;
    const item: ToastItem = {
      id,
      message: toast.message,
      tone: toast.tone ?? 'neutral',
      action: toast.action,
      durationMs: toast.durationMs ?? (toast.action ? 7000 : 4500),
    };
    setItems((prev) => [...prev.filter((t) => t.id !== id), item].slice(-3));
    return id;
  }, []);

  const api = useMemo(() => ({ show, dismiss }), [show, dismiss]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      {createPortal(
        <div className="ps-toasts" data-toast-region="" aria-live="polite" aria-relevant="additions text">
          {items.map((item) => (
            <ToastView key={item.id} item={item} onDismiss={() => dismiss(item.id)} />
          ))}
        </div>,
        document.body,
      )}
    </ToastContext.Provider>
  );
}

function ToastView({ item, onDismiss }: { item: ToastItem; onDismiss: () => void }) {
  const [paused, setPaused] = useState(false);
  const remaining = useRef(item.durationMs);
  const startedAt = useRef(Date.now());

  useEffect(() => {
    if (paused) return;
    startedAt.current = Date.now();
    const timer = window.setTimeout(onDismiss, remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(800, remaining.current - (Date.now() - startedAt.current));
    };
  }, [paused, onDismiss]);

  return (
    <div
      className={`ps-toast ps-toast--${item.tone}`}
      role="status"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
    >
      <span className="ps-toast__message">{item.message}</span>
      {item.action && (
        <button
          type="button"
          className="ps-toast__action"
          onClick={() => {
            item.action?.onAction();
            onDismiss();
          }}
        >
          {item.action.label}
        </button>
      )}
      <button type="button" className="ps-toast__close" aria-label="Chiudi notifica" onClick={onDismiss}>
        <Icon name="close" size={16} />
      </button>
    </div>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast fuori da ToastProvider');
  return ctx;
}
