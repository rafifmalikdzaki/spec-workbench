import type { ReactNode } from 'react'
import { Icon, type IconName } from './icons'

export function SidebarItem({ icon, iconSize = 15, label, active, onAction, ariaLabel, badge, trailing, title }: {
  icon: IconName
  iconSize?: number
  label: ReactNode
  active?: boolean
  onAction: () => void
  ariaLabel?: string
  badge?: boolean
  trailing?: ReactNode
  title?: string
}) {
  return <button type="button" className="sidebar-item" aria-label={ariaLabel}
    aria-current={active ? 'page' : undefined} onClick={onAction} title={title}>
    <span className="sidebar-icon" aria-hidden="true"><Icon name={icon} size={iconSize} /></span>
    <span className="sidebar-item-label">{label}</span>
    {badge && <i className="sidebar-dot" aria-hidden="true" />}
    {trailing !== undefined && <small>{trailing}</small>}
  </button>
}

export function SidebarSection({ label, count, children }: {
  label: string
  count?: number
  children: ReactNode
}) {
  return <section className="sidebar-section">
    <div className="sidebar-heading"><span>{label}</span>{count !== undefined && <small>{count}</small>}</div>
    {children}
  </section>
}
