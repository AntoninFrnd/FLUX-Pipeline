// ProjectContext.tsx — single source of truth for the active project.
//
// Usage:
//   const { project, projects, setProject, loading } = useProject()
//
// The active project is shared across every page, persisted to localStorage
// (instant on reload) and to the backend config.json (survives a restart).
// Mirrors the LanguageProvider pattern in i18n.tsx.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { api } from './api/client'
import { useTr } from './i18n'

const LS_KEY = 'flux.project'
const RETRY_MS = 3000

interface ProjectContextValue {
  project: string
  projects: string[]
  setProject: (name: string) => void
  refreshProjects: () => Promise<void>
  loading: boolean
}

const ProjectContext = createContext<ProjectContextValue | null>(null)

function readCachedProject(): string {
  try {
    return localStorage.getItem(LS_KEY) ?? ''
  } catch {
    return ''
  }
}

/** The project to open: the backend's, else the last one used here, else the first; an unread (empty) list rejects none. */
export function pickProject(active: string, cached: string, list: string[]): string {
  const known = (name: string) => !!name && (list.length === 0 || list.includes(name))
  return [active, cached].find(known) ?? list[0] ?? ''
}

export function ProjectProvider({ children }: { children: ReactNode }) {
  const { tr } = useTr()
  const [projects, setProjects] = useState<string[]>([])
  const [project, setProjectState] = useState<string>(readCachedProject)
  const [loading, setLoading] = useState(true)
  const lockedProject = useRef('')

  const refreshProjects = useCallback(async () => {
    try {
      const r = await api.getProjects()
      setProjects(r.projects)
    } catch {
      /* backend down — keep what we have */
    }
  }, [])

  // At start: the project list and the backend's active project. A failed list read is retried
  // until it answers, else the picker would stay on "no project" for the whole session.
  useEffect(() => {
    let alive = true
    let retry: ReturnType<typeof setTimeout> | undefined
    const load = async () => {
      const [list, active, locked] = await Promise.all([
        api.getProjects().then(r => r.projects).catch(() => null),
        api.getCurrentProject().then(r => r.project ?? '').catch(() => ''),
        // Unread: the backend still refuses the change.
        api.getSettings().then(s => s.sup_entry?.project ?? '').catch(() => ''),
      ])
      if (!alive) return
      lockedProject.current = locked
      if (list) setProjects(list)
      else retry = setTimeout(() => void load(), RETRY_MS)
      const pick = pickProject(active, readCachedProject(), list ?? [])
      setProjectState(pick)
      try {
        if (pick) localStorage.setItem(LS_KEY, pick)
      } catch {
        /* blocked storage */
      }
      setLoading(false)
    }
    void load()
    return () => {
      alive = false
      clearTimeout(retry)
    }
  }, [])

  // The list follows the global refresh; the project follows a change made in another FLUX
  // window ('storage' only fires in the windows that did not write).
  useEffect(() => {
    const onRefresh = () => void refreshProjects()
    const onStorage = (e: StorageEvent) => {
      if (e.key === LS_KEY && e.newValue) setProjectState(e.newValue)
    }
    window.addEventListener('flux:refresh', onRefresh)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener('flux:refresh', onRefresh)
      window.removeEventListener('storage', onStorage)
    }
  }, [refreshProjects])

  const setProject = useCallback((name: string) => {
    // A supervisor inside another account stays on that project (ADR 0087).
    if (lockedProject.current && name !== lockedProject.current) {
      toast.error(tr(`Compte ouvert pour le projet ${lockedProject.current} seulement : reviens sur ton compte d'abord.`, `Account opened for the project ${lockedProject.current} only: go back to your account first.`))
      return
    }
    setProjectState(name)
    try {
      localStorage.setItem(LS_KEY, name)
    } catch {
      /* blocked storage */
    }
    // persist; the UI already reflects the change. Confirm with a discreet
    // toast on success, mirroring the publish feedback pattern.
    void api
      .setCurrentProject(name)
      .then(() => {
        if (name) toast.success(tr(`Projet : ${name}`, `Project: ${name}`))
      })
      .catch(() => {
        /* keep local choice even if the backend rejects it */
      })
  }, [])

  return (
    <ProjectContext.Provider value={{ project, projects, setProject, refreshProjects, loading }}>
      {children}
    </ProjectContext.Provider>
  )
}

export function useProject(): ProjectContextValue {
  const ctx = useContext(ProjectContext)
  if (!ctx) throw new Error('useProject must be used within a ProjectProvider')
  return ctx
}
