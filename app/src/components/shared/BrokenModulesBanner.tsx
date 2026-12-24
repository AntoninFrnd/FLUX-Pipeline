// BrokenModulesBanner — names the FLUX modules that did not start. The others keep working, so without this
// strip a page of a broken module would only look empty.
import { useEffect, useState } from 'react'
import { TriangleAlert, X } from 'lucide-react'
import { api } from '../../api/client'
import { useTr } from '../../i18n'
import { useBackendStatus } from '../../hooks/useBackendStatus'

export function BrokenModulesBanner() {
  const { tr } = useTr()
  const { status } = useBackendStatus()
  const [broken, setBroken] = useState<[name: string, error: string][]>([])

  // The states are computed once when the service starts: read again only after a restart.
  useEffect(() => {
    if (status !== 'ready') return
    api.getHealth()
      .then(({ bricks }) => setBroken(Object.entries(bricks).filter(([, brick]) => brick.state === 'down').map(([name, brick]) => [name, brick.error ?? ''])))
      .catch(() => { /* the reconnect strip already says it */ })
  }, [status])

  if (!broken.length) return null

  const names = broken.map(([name]) => name).join(', ')
  const errors = broken.map(([name, error]) => `${name} : ${error}`).join('\n')
  return <div role="status" className="broken-modules" title={errors}>
    <TriangleAlert size={13} strokeWidth={1.75} />
    <span>{tr(`Module indisponible : ${names}. Le reste de FLUX fonctionne ; relance FLUX, ou montre ce message à ton TD.`, `Module unavailable: ${names}. The rest of FLUX works; restart FLUX, or show this message to your TD.`)}</span>
    <button onClick={() => setBroken([])} aria-label={tr('Fermer', 'Close')}><X size={13} /></button>
  </div>
}
