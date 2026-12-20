import type { ReactNode } from 'react'

export type IconName =
  | 'boards' | 'library' | 'protocol' | 'process' | 'diagram' | 'external'
  | 'activity' | 'review' | 'export' | 'design' | 'impact' | 'history'
  | 'stack' | 'evidence' | 'traces' | 'plus' | 'search' | 'folder'
  | 'note' | 'frame' | 'spark' | 'arrowRight' | 'grid' | 'map' | 'copy'

const paths: Record<IconName, ReactNode> = {
  boards: <>
    <rect x="3" y="3" width="7" height="7" rx="1.5" />
    <rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" />
    <rect x="14" y="14" width="7" height="7" rx="1.5" />
  </>,
  library: <>
    <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
    <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
  </>,
  protocol: <>
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <path d="M14 2v6h6M8 13h8M8 17h6" />
  </>,
  process: <circle cx="12" cy="12" r="3.5" fill="currentColor" stroke="none" />,
  diagram: <path d="M12 3l4.5 9-4.5 9-4.5-9z" />,
  external: <>
    <path d="M7 17 17 7M8 7h9v9" />
  </>,
  activity: <path d="M3 12h4l2.5-7 4 14 2.5-7H21" />,
  review: <>
    <path d="M9 11l3 3L22 4" />
    <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
  </>,
  export: <>
    <path d="M12 3v12M7 10l5 5 5-5M5 21h14" />
  </>,
  design: <>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
  </>,
  impact: <>
    <circle cx="12" cy="12" r="9" />
    <circle cx="12" cy="12" r="4.5" />
    <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" />
  </>,
  history: <>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </>,
  stack: <>
    <path d="m12 2 9 5-9 5-9-5z" />
    <path d="m3 12 9 5 9-5M3 17l9 5 9-5" />
  </>,
  evidence: <>
    <path d="M4 20V10M10 20V4M16 20v-7M2 20h20" />
  </>,
  traces: <path d="M4 6h16M4 12h11M4 18h6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  search: <>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.5-3.5" />
  </>,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />,
  note: <>
    <path d="M4 4h16v12l-4 4H4z" />
    <path d="M16 20v-4h4M8 9h8M8 13h5" />
  </>,
  frame: <>
    <path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4" />
  </>,
  spark: <>
    <path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" />
    <path d="m18.5 15 .8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z" />
  </>,
  arrowRight: <path d="M5 12h14M13 6l6 6-6 6" />,
  grid: <>
    <path d="M4 9h16M4 15h16M9 4v16M15 4v16" />
    <rect x="2.5" y="2.5" width="19" height="19" rx="3" />
  </>,
  map: <>
    <path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z" />
    <path d="M9 3v15M15 6v15" />
  </>,
  copy: <>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
  </>,
}

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return <svg className="ui-icon" width={size} height={size} viewBox="0 0 24 24"
    fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"
    aria-hidden="true" focusable="false">{paths[name]}</svg>
}
