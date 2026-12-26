export function mountRooms(options: {
  canvas: HTMLCanvasElement
  tags: HTMLElement
  onEnter: (team: 'dev' | 'sales' | 'social') => void
}): { leave: () => void; destroy: () => void }
