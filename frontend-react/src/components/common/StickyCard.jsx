import React from 'react'

export default function StickyCard({ label, value, meta, color = 'blue', tilt = '-1deg' }) {
  const bgMap = {
    blue: '#C9D9E9',
    sage: '#D2E2CF',
    pink: '#E9C5CC',
    butter: '#F0D66B',
  }

  return (
    <div
      className="sticky-card flex-1 basis-[200px]"
      style={{
        backgroundColor: bgMap[color] || bgMap.blue,
        transform: `rotate(${tilt})`,
      }}
    >
      <div className="font-mono text-[12px] text-ink">{label}</div>
      <div className="font-display text-[44px] leading-none text-ink mt-1 break-words">
        {value}
      </div>
      {meta ? (
        <div className="font-mono text-[11px] leading-snug text-[#4A443A] mt-1">{meta}</div>
      ) : null}
    </div>
  )
}
