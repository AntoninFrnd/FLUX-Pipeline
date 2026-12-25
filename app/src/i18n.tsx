// i18n.tsx — lightweight FR/EN internationalization for the FLUX UI.
//
// Usage:
//   const { t, lang, setLang } = useI18n()
//   <span>{t('nav.home')}</span>
//   <span>{t('activity.entries', { n: 3 })}</span>   // "{n}" placeholders
//
// Strings live in STRINGS keyed by a namespaced id, with the FR and EN value
// co-located so a translator sees both at once. Missing keys fall back to FR,
// then to the key itself (so an un-migrated string is still visible).

import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from './api/client'

export type Lang = 'fr' | 'en'

const LS_KEY = 'flux.lang'

// ── dictionary ────────────────────────────────────────────────────────────────
// Add keys here as strings are migrated. { fr, en } per key.
export const STRINGS: Record<string, { fr: string; en: string }> = {
  // titlebar
  'titlebar.refresh':        { fr: 'Rafraîchir les données',   en: 'Refresh data' },
  'titlebar.pin':            { fr: 'Garder FLUX au premier plan', en: 'Keep FLUX on top' },
  'titlebar.unpin':          { fr: 'Ne plus garder au premier plan', en: 'Stop keeping on top' },
  'titlebar.refreshDone':    { fr: 'Données rafraîchies',      en: 'Refresh done' },
  'titlebar.notifications':  { fr: 'Activité & notifications', en: 'Activity & notifications' },
  'titlebar.settings':       { fr: 'Paramètres',               en: 'Settings' },
  'titlebar.closeFlux':      { fr: 'Fermer FLUX ?',            en: 'Close FLUX?' },
  'titlebar.closeHint':      { fr: 'Les logiciels ouverts (Maya, Houdini…) restent ouverts. Pense quand même à sauvegarder tes scènes.', en: 'Open software (Maya, Houdini…) stays open. Remember to save your scenes anyway.' },
  'titlebar.slideToClose':   { fr: 'Glisse pour fermer FLUX',  en: 'Slide to close FLUX' },
  'titlebar.cancel':         { fr: 'Annuler',                  en: 'Cancel' },

  // slide-to-confirm (Production lock / archive, 2026-10-09)
  'confirm.slideToUnlock':   { fr: 'Glisse pour déverrouiller', en: 'Slide to unlock' },
  'confirm.slideToArchive':  { fr: 'Glisse pour archiver',      en: 'Slide to archive' },

  // backend status / reconnect banner
  'backend.starting':        { fr: 'Démarrage du service FLUX…', en: 'Starting the FLUX service…' },
  'backend.retrying':        { fr: 'Reconnexion au service FLUX…', en: 'Reconnecting to the FLUX service…' },
  'backend.down':            { fr: 'Service FLUX indisponible', en: 'FLUX service unavailable' },
  'backend.downHint':        { fr: "Un antivirus (Avast, Defender...) bloque peut-être le service au démarrage. FLUX réessaie automatiquement ; autorise FLUX dans ton antivirus si besoin.", en: 'An antivirus (Avast, Defender...) may be blocking the service at launch. FLUX keeps retrying automatically; allow FLUX in your antivirus if needed.' },
  'backend.retry':           { fr: 'Réessayer maintenant',     en: 'Retry now' },
  'backend.reconnected':     { fr: 'Service FLUX reconnecté',  en: 'FLUX service reconnected' },

  // settings popover
  'settings.title':          { fr: 'Paramètres',               en: 'Settings' },
  'settings.user':           { fr: 'UTILISATEUR',              en: 'USER' },
  'settings.workspace':      { fr: 'WORKSPACE',                en: 'WORKSPACE' },
  'settings.changeDir':      { fr: 'Changer de répertoire…',   en: 'Change directory…' },
  'settings.addDir':         { fr: 'Ajouter un répertoire…',   en: 'Add directory…' },
  'settings.changing':       { fr: 'Changement…',              en: 'Changing…' },
  'settings.accent':         { fr: "COULEUR D'ACCENT",         en: 'ACCENT COLOR' },
  'settings.dccs':           { fr: 'LOGICIELS',                en: 'SOFTWARE' },
  'settings.bridges.all':     { fr: 'Installer tous les bridges', en: 'Install all bridges' },
  'settings.bridges.hint':    { fr: 'Installe le bridge FLUX dans chaque logiciel détecté sur ce poste (et la librairie Photoshop).', en: 'Installs the FLUX bridge in every software detected on this machine (and the Photoshop library).' },
  'settings.bridges.running': { fr: 'Installation…',            en: 'Installing…' },
  'settings.bridges.ok':      { fr: 'installé',                 en: 'installed' },
  'settings.bridges.skip':    { fr: 'non détecté',              en: 'not detected' },
  'settings.bridges.error':   { fr: 'erreur',                   en: 'error' },
  'settings.bridges.summary': { fr: '{ok} installé(s), {skip} ignoré(s), {error} erreur(s)', en: '{ok} installed, {skip} skipped, {error} error(s)' },
  'settings.bridges.restart': { fr: 'Relance les logiciels ouverts pour charger le bridge.', en: 'Restart open software to load the bridge.' },
  'settings.doc.hint':        { fr: 'Manuel de FLUX',           en: 'FLUX manual' },
  'settings.doc.open':        { fr: 'Ouvrir dans le navigateur', en: 'Open in the browser' },
  'settings.doc.folder':      { fr: 'Dossier FLUX_DOC',         en: 'FLUX_DOC folder' },
  'settings.doc.where':       { fr: 'Le manuel est aussi rangé dans le dossier FLUX_DOC du workspace.', en: 'The manual is also stored in the FLUX_DOC folder of the workspace.' },
  'settings.doc.flux':        { fr: 'FLUX',                     en: 'FLUX' },
  'settings.doc.flows':       { fr: 'Flows',                    en: 'Flows' },
  'settings.doc.flowsHint':   { fr: 'Manuel des Flows : le graph d\'automatisation et ses nodes', en: 'Flows manual: the automation graph and its nodes' },
  'settings.interface':      { fr: 'INTERFACE',                en: 'INTERFACE' },
  'settings.resetUi':        { fr: "Réinitialiser l'interface", en: 'Reset the interface' },
  'settings.language':       { fr: 'LANGUE',                   en: 'LANGUAGE' },
  'settings.logColors':      { fr: 'COULEURS DES LOGS',        en: 'LOG COLORS' },
  'settings.logColorsReset': { fr: 'Réinitialiser',           en: 'Reset' },
  'settings.version':        { fr: 'VERSION',                  en: 'VERSION' },
  'log.debug':               { fr: 'Debug',                    en: 'Debug' },
  'log.info':                { fr: 'Info',                     en: 'Info' },
  'log.warning':             { fr: 'Avertissement',            en: 'Warning' },
  'log.error':               { fr: 'Erreur',                   en: 'Error' },

  // nav / sidebar
  'nav.home':                { fr: 'Accueil',                  en: 'Home' },
  'nav.folderManager':       { fr: 'Folder Manager',           en: 'Folder Manager' },
  'nav.publisher':           { fr: 'Publisher',                en: 'Publisher' },
  'nav.templateEditor':      { fr: 'Éditeur de templates',     en: 'Template Editor' },
  'nav.shelfManager':        { fr: 'Shelf Manager',            en: 'Shelf Manager' },
  'nav.tool':                { fr: 'TOOL',                     en: 'TOOL' },
  'nav.production':          { fr: 'Production',               en: 'Production' },
  'nav.calendar':            { fr: 'Calendrier',               en: 'Calendar' },
  'nav.actionPublish':       { fr: 'Publish (action)',         en: 'Publish (action)' },
  'settings.navRail':        { fr: 'Barre de navigation fine (logos seuls)', en: 'Thin navigation bar (icons only)' },
  'nav.production.pin':      { fr: 'Garder Production ouvert', en: 'Keep Production open' },
  'nav.production.unpin':    { fr: 'Ne plus garder Production ouvert', en: 'Stop keeping Production open' },
  'nav.production.modes':    { fr: 'Modes de production',      en: 'Production modes' },

  // production tab
  'prod.mode.asset':         { fr: 'Assets',                   en: 'Assets' },
  'prod.mode.shot':          { fr: 'Shots',                    en: 'Shots' },
  'prod.table.expand':       { fr: 'Déplier',                  en: 'Expand' },
  'prod.table.collapse':     { fr: 'Replier',                  en: 'Collapse' },
  'prod.preview.source':     { fr: 'Source de l\'aperçu',      en: 'Preview source' },
  'prod.preview.sourceHint': { fr: 'Clic droit : source de l\'aperçu (partagée avec la Timeline)', en: 'Right-click: preview source (shared with the Timeline)' },
  'prod.newAsset':           { fr: 'Nouvel asset',             en: 'New asset' },
  'prod.newGroup':           { fr: 'Nouveau groupe',           en: 'New group' },
  'prod.newTask':            { fr: 'Nouvelle tâche',           en: 'New task' },
  'prod.assetName':          { fr: 'Nom',                      en: 'Name' },
  'prod.taskName':           { fr: 'Libellé',                  en: 'Label' },
  'prod.typeTokens':         { fr: 'Tokens TYPE liés',         en: 'Linked TYPE tokens' },
  'prod.rename':             { fr: 'Renommer',                 en: 'Rename' },
  'prod.duplicate':          { fr: 'Dupliquer',                en: 'Duplicate' },
  'prod.delete':             { fr: 'Supprimer',                en: 'Delete' },
  'prod.emptyGrid':          { fr: 'Aucun asset pour le moment. Sélectionne une catégorie et crée-en un.', en: 'No assets yet. Pick a category and create one.' },
  'prod.tabTasks':           { fr: 'Tâches',                   en: 'Tasks' },
  'prod.notes':              { fr: 'Notes',                    en: 'Notes' },
  'prod.progress':           { fr: 'Progression',                  en: 'Progress' },
  'prod.links':              { fr: 'Liens',                    en: 'Links' },
  'prod.retakes':            { fr: 'Retakes',                  en: 'Retakes' },
  'prod.subtasks':           { fr: 'Sous-tâches',              en: 'Subtasks' },
  'prod.addSubtask':         { fr: 'Ajouter une sous-tâche',   en: 'Add a subtask' },
  'prod.taskNotePlaceholder': { fr: 'Note globale de la tâche...', en: 'Global task note...' },
  'prod.pickVersion':        { fr: 'Choisir la version',      en: 'Pick the version' },
  'prod.noPublishes':        { fr: 'Aucun publish encore',     en: 'No publishes yet' },
  'prod.autoBadge':          { fr: 'auto',                     en: 'auto' },
  'prod.noProject':          { fr: 'Aucun projet actif — choisis-en un dans le Folder Manager.', en: 'No active project — pick one in the Folder Manager.' },
  'prod.newRetake':          { fr: 'Nouveau retake',           en: 'New retake' },
  'prod.retakeText':         { fr: 'Décris le retake',         en: 'Describe the retake' },
  'prod.retakeAdd':          { fr: 'Ajouter',                  en: 'Add' },
  'prod.retakeClose':        { fr: 'Marquer traité',           en: 'Mark done' },
  'prod.retakeReopen':       { fr: 'Rouvrir',                  en: 'Reopen' },
  'prod.publishesUnmatched': { fr: 'Publishs non reconnus',    en: 'Unrecognised publishes' },
  'prod.filter.fav':         { fr: 'Favoris',                  en: 'Favorites' },
  'prod.newSequence':        { fr: 'Nouvelle séquence',        en: 'New sequence' },
  'prod.newShot':            { fr: 'Nouveau shot',             en: 'New shot' },
  'prod.inheritTasks':       { fr: 'Hériter des tâches de la séquence', en: 'Inherit sequence tasks' },
  'prod.inheritAssets':      { fr: 'Hériter des assets de la séquence', en: 'Inherit sequence assets' },
  'prod.tabAssets':          { fr: 'Assets',                   en: 'Assets' },
  'prod.emptyTimeline':      { fr: 'Aucune séquence. Utilise le menu Créer.', en: 'No sequences yet. Use the Create menu.' },
  'prod.seqNumber':          { fr: 'Numéro',                   en: 'Number' },
  'prod.shotNumber':         { fr: 'Numéro',                   en: 'Number' },
  'prod.zoom':               { fr: 'Zoom',                     en: 'Zoom' },

  // Template Editor (RETAKES-3)
  'te.title':        { fr: 'Éditeur de templates',            en: 'Template Editor' },
  'te.subtitle':     { fr: 'Presets réutilisables déposables dans le folder manager', en: 'Reusable presets you can drop into the folder manager' },
  'te.project':      { fr: 'Projet',                          en: 'Project' },
  'te.noProject':    { fr: 'Aucun projet sélectionné',        en: 'No project selected' },
  'te.add':          { fr: 'Ajouter un preset',               en: 'Add a preset' },
  'te.empty':        { fr: 'Aucun preset. Ajoutes-en un.',    en: 'No presets yet. Add one.' },
  'te.slotEmpty':    { fr: 'vide',                            en: 'empty' },
  'te.linked':       { fr: 'linké',                           en: 'linked' },
  'te.link':         { fr: 'Linker un fichier',               en: 'Link a file' },
  'te.unlink':       { fr: 'Délinker',                        en: 'Unlink' },
  'te.rename':       { fr: 'Renommer',                        en: 'Rename' },
  'te.remove':       { fr: 'Supprimer le slot',               en: 'Remove slot' },
  'te.dropInto':     { fr: 'Déposer dans…',                   en: 'Drop into…' },
  'te.dropOk':       { fr: 'Déposé',                          en: 'Dropped' },
  'te.linkOk':       { fr: 'Fichier linké',                   en: 'File linked' },
  'te.err':          { fr: 'Échec',                           en: 'Failed' },
  'te.task':         { fr: 'TÂCHE',                           en: 'TASK' },
  'te.soft':         { fr: 'SOFT',                            en: 'SOFT' },
  'te.taskNone':     { fr: '— aucune —',                      en: '— none —' },
  'te.softNone':     { fr: '— aucun —',                       en: '— none —' },
  'te.metaOk':       { fr: 'Assignation mise à jour',         en: 'Assignment updated' },

  // Folder manager quick-drop (RETAKES-3)
  'fm.presetDropOk': { fr: 'déposé ici',                      en: 'dropped here' },
  'fm.presetHint':   { fr: 'Déposer un preset dans ce dossier', en: 'Drop a preset into this folder' },

  // hub
  'hub.hello':               { fr: 'Bonjour',                  en: 'Hello' },
  'hub.yourTasks':           { fr: 'TES TÂCHES',               en: 'YOUR TASKS' },
  'hub.yourRetakes':         { fr: 'TES RETAKES',              en: 'YOUR RETAKES' },
  'hub.noRetake':            { fr: 'Aucun retake sur tes tâches.', en: 'No retake on your tasks.' },
  'hub.sortConcernHint':     { fr: 'Tes tâches en retake (RTK) d’abord, puis la deadline la plus proche, puis la priorité', en: 'Your tasks in retake (RTK) first, then the nearest deadline, then priority' },
  'prod.refNoProject':       { fr: 'Aucun projet actif : dépôt impossible', en: 'No active project: cannot drop' },
  'prod.refNoSeq':           { fr: 'Séquence du plan introuvable : dépôt impossible', en: 'Shot sequence not found: cannot drop' },
  'prod.refResolveFailed':   { fr: 'Chemin de la tâche non résolu ({err}) : dépôt impossible', en: 'Task path not resolved ({err}): cannot drop' },
  'prod.refUnresolved':      { fr: 'Chemin de la tâche non résolu : dépôt impossible', en: 'Task path not resolved: cannot drop' },
  'prod.refNoFile':          { fr: 'Glisse un fichier depuis l’explorateur', en: 'Drag a file from the file explorer' },
  'hub.teamChat':            { fr: 'TEAM CHAT',                en: 'TEAM CHAT' },
  'hub.chatNoProject':       { fr: 'Aucun projet actif : choisis-en un pour voir son chat.', en: 'No active project: pick one to see its chat.' },
  'hub.noMessage':           { fr: 'Aucun message',            en: 'No message' },
  'hub.messagePlaceholder':  { fr: 'Message…  (@ pour mentionner)', en: 'Message…  (@ to mention)' },

  // activity page
  'activity.markAllRead':    { fr: 'Tout marquer lu',          en: 'Mark all read' },
  'activity.loadOlder':      { fr: 'Charger l’historique plus ancien', en: 'Load older history' },
  'activity.historyLoading': { fr: 'Chargement…',              en: 'Loading…' },
  'activity.historyLoadFail':{ fr: 'Échec du chargement de l’historique', en: 'Failed to load history' },
  'activity.filter.all':     { fr: 'Tout',                     en: 'All' },
  'activity.filter.mentions': { fr: 'Mentions',                en: 'Mentions' },
  'activity.filter.publishes': { fr: 'Publishes',              en: 'Publishes' },
  'activity.filter.imports': { fr: 'Imports',                  en: 'Imports' },
  'activity.filter.updates': { fr: 'Updates',                  en: 'Updates' },
  'activity.filter.errors':  { fr: 'Erreurs',                  en: 'Errors' },
  'activity.view.self':     { fr: 'Pour moi',                 en: 'For me' },
  'activity.view.global':   { fr: 'Projet',                   en: 'Project' },
  'activity.view.selfHint': { fr: 'Mes shots suivis, mes tâches favorites et assignées, mes mentions', en: 'My followed shots, favorite and assigned tasks, my mentions' },
  'activity.view.globalHint': { fr: 'Toute l’activité du projet actif', en: 'All activity of the active project' },
  'activity.noProject':     { fr: 'Choisis un projet pour voir son activité.', en: 'Pick a project to see its activity.' },
  'activity.selfEmptyNoFollow': { fr: 'Tu ne suis aucun shot. Dans Production, clic droit sur un shot > Suivre le shot. Les tâches qui te sont assignées arrivent ici aussi.', en: 'You follow no shot. In Production, right-click a shot > Follow shot. Tasks assigned to you show up here too.' },
  'activity.selfEmpty':     { fr: 'Rien de nouveau sur tes shots suivis et tes tâches.', en: 'Nothing new on your followed shots and tasks.' },
  'activity.followed':      { fr: 'Shots suivis',             en: 'Followed shots' },
  'activity.unfollow':      { fr: 'Ne plus suivre',           en: 'Unfollow' },
  'activity.shotGone':      { fr: 'Ce shot n’existe plus dans la production du projet', en: 'This shot no longer exists in the project production' },
  'activity.empty':          { fr: 'Aucune activité pour le moment.', en: 'No activity yet.' },
  'activity.openContext':    { fr: 'Ouvrir le contexte',       en: 'Open context' },
  'activity.copyPath':       { fr: 'Copier le chemin',         en: 'Copy path' },
  'activity.openInFolderManager': { fr: 'Ouvrir dans Folder Manager', en: 'Open in Folder Manager' },
  'activity.openInFolder':   { fr: 'Ouvrir dans le dossier',   en: 'Open in folder' },
  'activity.pathCopied':     { fr: 'Chemin copié',             en: 'Path copied' },
  'activity.pathCopyFail':   { fr: 'Impossible de copier le chemin', en: 'Could not copy path' },

  // USD page — layers editor

  // USD page — action bar

}

// ── runtime ───────────────────────────────────────────────────────────────────

function translate(key: string, lang: Lang, vars?: Record<string, string | number>): string {
  const entry = STRINGS[key]
  let s = entry ? (entry[lang] ?? entry.fr) : key
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v))
  return s
}

interface I18nContextValue {
  lang: Lang
  setLang: (l: Lang) => void
  t: (key: string, vars?: Record<string, string | number>) => string
}

const I18nContext = createContext<I18nContextValue | null>(null)

function readInitialLang(): Lang {
  try {
    const stored = localStorage.getItem(LS_KEY)
    if (stored === 'fr' || stored === 'en') return stored
  } catch { /* blocked storage */ }
  return navigator.language.toLowerCase().startsWith('fr') ? 'fr' : 'en'
}

/** `tr` for code outside a component (toasts, menu builders). LanguageProvider keeps <html lang>
 *  in sync with the UI language; call it from a function, never at module level. */
export function trNow(fr: string, en: string): string {
  return typeof document !== 'undefined' && document.documentElement.lang === 'en' ? en : fr
}

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(readInitialLang)

  // Sync the initial language from the backend settings once (may override the cache).
  useEffect(() => {
    api.getSettings().then(s => {
      // Before the first setup nobody has chosen a language yet: keep the one of Windows.
      if (!s.first_launch && (s.language === 'fr' || s.language === 'en')) {
        setLangState(s.language)
        try { localStorage.setItem(LS_KEY, s.language) } catch { /* blocked */ }
      }
    }).catch(() => { /* backend not up — keep cached */ })
  }, [])

  useEffect(() => { document.documentElement.lang = lang }, [lang])

  const setLang = useCallback((l: Lang) => {
    setLangState(l)
    try { localStorage.setItem(LS_KEY, l) } catch { /* blocked */ }
    void api.updateSettings({ language: l }).catch(() => { /* keep local choice */ })
  }, [])

  const t = useCallback(
    (key: string, vars?: Record<string, string | number>) => translate(key, lang, vars),
    [lang],
  )

  return <I18nContext.Provider value={{ lang, setLang, t }}>{children}</I18nContext.Provider>
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext)
  if (!ctx) throw new Error('useI18n must be used within a LanguageProvider')
  return ctx
}

/** Inline FR/EN pair for one-off UI strings: `tr('Tout', 'All')`. Prefer a STRINGS key when the
 *  text is shared between pages. `locale` is the BCP 47 tag for dates and numbers. */
export function useTr() {
  const { lang } = useI18n()
  return {
    lang,
    tr: (fr: string, en: string) => (lang === 'en' ? en : fr),
    locale: lang === 'en' ? 'en-GB' : 'fr-FR',
  }
}
