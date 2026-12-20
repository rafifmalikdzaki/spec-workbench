const TILE_COLORS = [
  '#f5f1e7',
  '#dce7d6',
  '#e7dff0',
  '#d9e5f2',
  '#f6e1d6',
  '#f0e5c8',
]

function colorAt(row: number, col: number) {
  const unit = Math.abs(Math.sin(row * 12.9898 + col * 78.233) * 43758.5453) % 1
  if (unit < 0.3) return TILE_COLORS[0]
  if (unit < 0.45) return TILE_COLORS[1]
  if (unit < 0.6) return TILE_COLORS[2]
  if (unit < 0.73) return TILE_COLORS[3]
  if (unit < 0.87) return TILE_COLORS[4]
  return TILE_COLORS[5]
}

export function Mosaic({ className = '' }: { className?: string }) {
  const tiles = []
  const cell = 34
  for (let row = -6; row < 7; row++) {
    for (let col = -9; col < 10; col++) {
      tiles.push(<rect key={`${row}:${col}`} x={col * cell} y={row * cell} width={cell} height={cell}
        fill={colorAt(row, col)} stroke="#191919" strokeOpacity=".2" strokeWidth="1" />)
    }
  }
  return <svg className={`mosaic ${className}`.trim()} viewBox="0 0 320 120"
    preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
    <g transform="translate(160 60) rotate(-28)">
      {tiles}
    </g>
  </svg>
}
