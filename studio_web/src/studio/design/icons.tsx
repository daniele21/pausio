// A few consistent stroke icons (no icon library). Decorative by default:
// the accessible name always comes from the surrounding control's text.
import type { ReactElement, SVGProps } from 'react';

export type IconName =
  | 'check'
  | 'close'
  | 'chevron-down'
  | 'chevron-right'
  | 'chevron-left'
  | 'arrow-right'
  | 'play'
  | 'pause'
  | 'hourglass'
  | 'alert'
  | 'info'
  | 'star'
  | 'map'
  | 'dots'
  | 'copy'
  | 'download'
  | 'refresh'
  | 'plus'
  | 'upload'
  | 'film'
  | 'spark'
  | 'compare'
  | 'chat'
  | 'undo'
  | 'queue'
  | 'restore'
  | 'trash';

const PATHS: Record<IconName, ReactElement> = {
  check: <path d="M4.5 12.5l4.5 4.5L19.5 6.5" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  'chevron-down': <path d="M6 9l6 6 6-6" />,
  'chevron-right': <path d="M9 6l6 6-6 6" />,
  'chevron-left': <path d="M15 6l-6 6 6 6" />,
  'arrow-right': <path d="M4 12h15M13 6l6 6-6 6" />,
  play: <path d="M8 5.5v13l10.5-6.5z" />,
  pause: <path d="M8 5.5v13M16 5.5v13" />,
  hourglass: <path d="M7 3.5h10M7 20.5h10M8 3.5c0 4.5 8 5 8 8.5s-8 4-8 8.5M16 3.5c0 4.5-8 5-8 8.5s8 4 8 8.5" />,
  alert: (
    <>
      <path d="M12 3.8l9 15.7H3z" />
      <path d="M12 10v4.2M12 17.1v.1" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 11v5.5M12 7.8v.1" />
    </>
  ),
  star: <path d="M12 4l2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z" />,
  map: (
    <>
      <circle cx="5.5" cy="6" r="2" />
      <circle cx="18.5" cy="6" r="2" />
      <circle cx="18.5" cy="18" r="2" />
      <path d="M7.5 6h9M5.5 8v6a4 4 0 004 4h7" />
    </>
  ),
  dots: (
    <>
      <circle cx="5.5" cy="12" r="1.4" />
      <circle cx="12" cy="12" r="1.4" />
      <circle cx="18.5" cy="12" r="1.4" />
    </>
  ),
  copy: (
    <>
      <rect x="8.5" y="8.5" width="11" height="11" rx="2" />
      <path d="M15.5 8.5V6.5a2 2 0 00-2-2h-7a2 2 0 00-2 2v7a2 2 0 002 2h2" />
    </>
  ),
  download: <path d="M12 4v11M7 10.5l5 5 5-5M5 19.5h14" />,
  refresh: <path d="M19 12a7 7 0 11-2.05-4.95M19 4.5V9h-4.5" />,
  plus: <path d="M12 5v14M5 12h14" />,
  upload: <path d="M12 19V8M7 12.5l5-5 5 5M5 4.5h14" />,
  film: (
    <>
      <rect x="6" y="3.5" width="12" height="17" rx="2" />
      <path d="M6 8h12M6 16h12" />
    </>
  ),
  spark: <path d="M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8zM18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" />,
  compare: <path d="M8 4v16M16 4v16M4 8h4M16 16h4M4 12h4M16 12h4" />,
  chat: <path d="M5 5.5h14a1.5 1.5 0 011.5 1.5v8.5a1.5 1.5 0 01-1.5 1.5h-7.5L7 20v-3H5a1.5 1.5 0 01-1.5-1.5V7A1.5 1.5 0 015 5.5z" />,
  undo: <path d="M9 7L4.5 11.5 9 16M5 11.5h9a5 5 0 010 10h-2" />,
  queue: <path d="M4 6.5h12M4 12h12M4 17.5h8M18 14.5v6l4-3z" />,
  restore: <path d="M5 12a7 7 0 102.05-4.95M5 4.5V9h4.5" />,
  trash: <path d="M5 7h14M10 7V5h4v2M7 7l1 12.5h8L17 7" />,
};

export function Icon({
  name,
  size = 18,
  ...rest
}: { name: IconName; size?: number } & Omit<SVGProps<SVGSVGElement>, 'name'>) {
  const filled = name === 'play' || name === 'star';
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor"
      strokeWidth={filled ? 1.2 : 1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {PATHS[name]}
    </svg>
  );
}
