# CONTEXT - `app/src/hooks/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Hooks de donnees : `useFlowsWs` (WS `/flows/ws` des Flows, modele `useDccStatus` : reconnexion 3 s, `onReconnect` pour relire le run), `useDccStatus`, `useActiveInstances`, `useBackendStatus`, `useActivity`, `useMentions`, `useFeeds`, `useCommentReadState`, `useProduction`, `useSettings`, `useFavorites`, `useEnabledDccs`.

`useEnabledDccs` (V8 U10) : DCC actives par utilisateur (`/settings/enabled-dccs`, `user_spec/<user>/UserSettings/User.json` cle `enabled_dccs`). `null` = toutes. Evenement `flux:enabled-dccs`. Liste DCC partagee : `lib/dccs.ts`.
`useVisibleDccs` : DCC affichees = `useEnabledDccs` restreint par la pref de profil `softwares` (ADR 0042, vide = toutes ; si le profil ne garde aucune DCC active, toutes les actives restent visibles). Utilise par Sidebar, StatusBar, Publisher, ShelfManager ; Settings > Logiciels reste sur `useEnabledDccs`.

Les intervalles viennent de `lib/pollIntervals.ts`.

`useSessionState` (U3, 2026-09-24) : useState garde en memoire le temps de la session (Map de module, oublie au relancement). Folder Manager (`fm.*` : dossier, onglets), Production (`prod.selection` par projet, onglets de taches `prod.specTabs:<projet>`) : on revient ou on etait.

`useProfile(project)` (bricks milestone 1, step 5) : libelles, pluriels, couleurs et ordre des cles FLUX (`type:char`, `status:WIP`, ...) depuis `GET /profile[?project=]`. Cache de module, une requete par projet ; vue vide (valeur brute, couleur neutre, tri alphabetique) tant que la route n'a pas repondu ou si elle echoue ; `flux:refresh` vide le cache. Logique pure dans `lib/profile.ts` (`profileView`). Les regles restent dans le code : classes creables (`Production/util.ts` `CATEGORY_ORDER`), statuts valides (`tracking.ts` `STATUS_TOKENS`), mapping Publisher (`TaskDetail.tsx`).

`usePipe(project)` : provider de chaque contrat (`GET /pipe`), cache de module par projet ; `loading` jusqu'a la premiere reponse ; `flux:refresh` relit en gardant l'ancienne valeur (ne pas demonter la vue native et sa sauvegarde en attente) ; echec = natif.
