/** Small line icons, drawn here so no icon package is needed. */
const PATHS = {
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14ZM20 20l-4-4',
  copy: 'M9 9h11v11H9zM15 9V4H4v11h5',
  word: 'M12 4v11M7 11l5 5 5-5M5 20h14',
  trace: 'M4 6h9M4 12h16M4 18h12',
  up: 'M7 11v9H4v-9zM7 11l4-7c1.500 0 2.500 1 2.500 2.500V10H19a1.500 1.500 0 0 1 1.500 1.800l-1.300 6.700A1.800 1.800 0 0 1 17.500 20H7',
  down: 'M17 13V4h3v9zM17 13l-4 7c-1.500 0-2.500-1-2.500-2.500V14H5a1.500 1.500 0 0 1-1.500-1.800l1.300-6.700A1.800 1.800 0 0 1 6.500 4H17',
  chat: 'M4 5h16v11H10l-5 4v-4H4z',
  doc: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6',
  page: 'M4 5h16v14H4zM4 9h16',
  ask: 'M5 12h13M13 6l6 6-6 6',
  mic: 'M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5 11a7 7 0 0 0 14 0M12 18v3',
}
export type IconName = keyof typeof PATHS

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name]} /></svg>
  )
}
