// TaskNav: the tasks of one asset or shot with their status, on the left of the task panel. One click changes task.

import { useTr } from '../../i18n'
import type { ProductionDepartment, ProductionStep } from '../../types'

interface Props {
  entityName:   string
  steps:        ProductionStep[]
  departmentOf: (task: ProductionStep) => ProductionDepartment | undefined
  taskId:       string
  subtask:      string
  statusBadge:  (task: ProductionStep, subtask: string) => React.ReactNode
  onOpen:       (taskId: string, subtask: string) => void
}

export function TaskNav({ entityName, steps, departmentOf, taskId, subtask, statusBadge, onOpen }: Props) {
  const { tr } = useTr()

  const row = (task: ProductionStep, sub: string, label: string) => {
    const current = task.id === taskId && sub === subtask
    return (
      <li key={`${task.id}|${sub}`} data-sub={Boolean(sub) || undefined} data-current={current || undefined}>
        <button type="button" aria-current={current || undefined} title={label} onClick={() => onOpen(task.id, sub)}>{label}</button>
        {statusBadge(task, sub)}
      </li>
    )
  }
  return (
    <nav className="task-nav" aria-label={tr(`Tâches de ${entityName}`, `Tasks of ${entityName}`)}>
      <h2 title={entityName}>{entityName}</h2>
      <ul>
        {steps.map(task => [
          row(task, '', departmentOf(task)?.name ?? task.name),
          ...(task.id === taskId ? task.known_tasks.map(sub => row(task, sub, sub)) : []),
        ])}
      </ul>
    </nav>
  )
}
