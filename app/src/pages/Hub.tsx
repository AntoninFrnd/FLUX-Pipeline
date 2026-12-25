import { useSettings }  from '../hooks/useSettings'
import { useProject }   from '../ProjectContext'
import { useProduction } from '../hooks/useProduction'
import { useI18n, useTr } from '../i18n'
import { MyTasks } from './home/MyTasks'
import { MyRetakes } from './home/MyRetakes'
import { MyContractTasks, NoContractRetakes } from './home/MyContractTasks'
import { usePipe } from '../hooks/usePipe'
import { ResizableColumn } from '../components/shared/ResizableColumn'


// Home page: two columns "Tes tâches" | "Tes retakes" (one production load shared by both).
// The team chat left the home page (ADR 0091): it is a TOOL widget now. The shortcut grid repeated the sidebar
// (ADR 0044); the recent activity feed lives in the title bar bell.
export function Hub() {
  const { t }         = useI18n()
  const { locale }    = useTr()
  const { settings }  = useSettings()
  const user          = settings?.username ?? 'User'
  const username      = settings?.username ?? ''
  const { project }   = useProject()
  const pipe          = usePipe(project || null)

  const dateStr = new Date().toLocaleDateString(locale, { weekday: 'long', day: 'numeric', month: 'long' })

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>

      {/* header: one line */}
      <div className="page-toolbar" style={{ gap: 12 }}>
        <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--ink)' }}>
          {t('hub.hello')}, <span style={{ color: 'var(--accent-hi)' }}>{user}</span>
        </div>
        <div style={{ fontSize: 11, color: 'var(--ink-3)', textTransform: 'capitalize' }}>{dateStr}</div>
      </div>

      {/* body: waits for the pipe, a project not served by FLUX never mounts useProduction */}
      {pipe.loading ? <div style={{ flex: 1 }} />
        : project && !pipe.native ? <HubColumns left={<MyContractTasks project={project} username={username} />} right={<NoContractRetakes />} />
        : <HubNative project={project} username={username} />}
    </div>
  )
}

function HubNative({ project, username }: { project: string | null; username: string }) {
  const prod = useProduction(project || null)
  return <HubColumns left={<MyTasks project={project} username={username} prod={prod} />}
    right={<MyRetakes project={project} username={username} prod={prod} />} />
}

// Two columns: tes tâches | tes retakes, each scrolls.
function HubColumns({ left, right }: { left: React.ReactNode; right: React.ReactNode }) {
  return <div style={{ flex: 1, display: 'flex', minHeight: 0 }}>
    <ResizableColumn id="home" side="left" start="50%" min={300} keep={300} style={{ display: 'flex', flexDirection: 'column', minHeight: 0 }}>{left}</ResizableColumn>
    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', minHeight: 0 }}>{right}</div>
  </div>
}
