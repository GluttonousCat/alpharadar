// Sidebar icons: one 24px line set drawn in currentColor, so the active, hover and
// disabled colours of the navigation apply to them as they do to the labels.
const PATHS = {
  chat: <>
    <path d="M5 4.5h14a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2h-7.2L7 20.5V17H5a2 2 0 0 1-2-2V6.5a2 2 0 0 1 2-2Z" />
    <path d="M12 7.6l.85 1.95 1.95.85-1.95.85L12 13.2l-.85-1.95-1.95-.85 1.95-.85Z" fill="currentColor" stroke="none" />
  </>,
  market: <>
    <path d="M8 3.5v3M8 15.5v4M16 5.5v4M16 16v2.5" />
    <rect x="5.5" y="6.5" width="5" height="9" rx="1.2" />
    <rect x="13.5" y="9.5" width="5" height="6.5" rx="1.2" />
  </>,
  quant: <>
    <path d="M4 4v15.5a.5.5 0 0 0 .5.5H20" />
    <path d="m7.5 15 3.5-4.5 3 2.5 4.5-6" />
    <circle cx="11" cy="10.5" r="1.1" fill="currentColor" stroke="none" />
    <circle cx="14" cy="13" r="1.1" fill="currentColor" stroke="none" />
  </>,
  chain: <>
    <circle cx="6" cy="7" r="2.5" />
    <circle cx="18" cy="7" r="2.5" />
    <circle cx="12" cy="17.5" r="2.5" />
    <path d="M8.5 7h7M7.3 9.2l3.5 6M16.7 9.2l-3.5 6" />
  </>,
  reports: <>
    <path d="M14 3H7.5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V7.5Z" />
    <path d="M14 3v4.5h4.5M9 12.5h6M9 16.5h4" />
  </>,
  monitor: <>
    <rect x="3" y="4" width="18" height="13" rx="2" />
    <path d="M6.5 11h2.6l1.6-3 2.6 6 1.6-3h2.6M9 20.5h6M12 17v3.5" />
  </>,
  users: <>
    <circle cx="9.5" cy="8" r="3.2" />
    <path d="M3.5 19.5a6 6 0 0 1 12 0M16 5.1a3.2 3.2 0 0 1 0 5.8M18 14.2a5.6 5.6 0 0 1 2.5 5.3" />
  </>,
  lock: <>
    <rect x="5" y="10.5" width="14" height="10" rx="2" />
    <path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3M12 14.5v2" />
  </>,
}

export default function NavIcon({ name }) {
  return <svg className="nav-glyph" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">{PATHS[name]}</svg>
}
