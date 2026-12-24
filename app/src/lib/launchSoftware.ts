// launchSoftware: opens a software from FLUX and says how it went, the same way from the launcher and from a task.

import { toast } from 'sonner'
import { api, type LaunchResult } from '../api/client'
import { trNow } from '../i18n'

/** Open the software *key* on this PC, in the version of the project unless *version* is given. True once it is starting. */
export async function launchSoftware(key: string, name: string, version?: string): Promise<boolean> {
  let launched = false
  await guardMayaPort(key, async () => {
    const result = await api.launchDcc(key, version)
    launched = !!result.launched
    reportLaunch(name, result, async other => { await launchSoftware(key, name, other) })
  })
  return launched
}

/** Wait until the software that is starting answers FLUX. False when it still does not after *seconds*. */
export async function softwareReady(key: string, seconds = 240): Promise<boolean> {
  const deadline = Date.now() + seconds * 1000
  while (Date.now() < deadline) {
    const { connected } = await api.pingDcc(key).catch(() => ({ connected: false }))
    if (connected) return true
    await new Promise(resolve => setTimeout(resolve, 2000))
  }
  return false
}

// Before launching Maya, check for a stuck ("zombie") Maya still holding the
// commandPort (port 7001). A close-before-ready or force-killed session can leave
// a headless maya.exe holding the port so every new Maya fails to bind it. When
// detected we don't launch silently — we ask first (a toast with a "close it &
// launch" action), then reap and proceed. For non-Maya, or a free port, launch now.
export async function guardMayaPort(key: string, proceed: () => Promise<void>): Promise<void> {
  if (key !== 'maya') { await proceed(); return }
  let stuck = false
  try { stuck = (await api.getMayaPortStatus()).stuck } catch { stuck = false }
  if (!stuck) { await proceed(); return }
  toast.warning(trNow('Une instance Maya bloquée occupe le port 7001', 'A stuck Maya instance holds port 7001'), {
    description: trNow('Ferme-la pour pouvoir lancer une nouvelle session Maya connectée à FLUX.', 'Close it to start a new Maya session connected to FLUX.'),
    duration: 12000,
    action: {
      label: trNow('La fermer et lancer', 'Close it and launch'),
      onClick: () => { void (async () => {
        try {
          const r = await api.reapMayaPort()
          if (r.killed) { toast.success(trNow('Instance Maya bloquée fermée', 'Stuck Maya instance closed')); await proceed() }
          else toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 })
        } catch { toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 }) }
      })() },
    },
  })
}

// Says how a launch went. The project's version missing here: nothing started, launching another one is the artist's choice.
export function reportLaunch(name: string, res: LaunchResult, launchVersion: (version: string) => Promise<void>, detail = ''): void {
  if (res.launched) { toast.success(`${name} ${trNow('lancé', 'launched')}${detail}`, { duration: 4000 }); return }
  if (!res.missing_version) { toast.error(`${name} · ${trNow('introuvable', 'not found')}`, { duration: 6000 }); return }
  const installed = res.installed ?? []
  const other = installed[0]
  toast.error(trNow(`${name} ${res.missing_version} n’est pas installé sur ce PC`, `${name} ${res.missing_version} is not installed on this PC`), {
    description: `${trNow('C’est la version du projet. Installées ici :', 'It is the project’s version. Installed here:')} ${installed.join(', ') || trNow('aucune', 'none')}`,
    duration: 15000,
    action: other ? { label: trNow(`Lancer ${other} cette fois`, `Launch ${other} this time`), onClick: () => void launchVersion(other) } : undefined,
  })
}
