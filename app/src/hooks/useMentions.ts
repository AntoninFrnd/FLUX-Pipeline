// useMentions.ts — thin subscriber to the shared mentions feed (see useFeeds).
//
// Polling now lives in FeedsProvider (one poller for the whole app); this
// wrapper exposes just the unread count + a manual refresh so existing call
// sites (Sidebar badge) are unchanged.

import { useEffect } from 'react'
import { api } from '../api/client'
import { useMentionsFeed } from './useFeeds'

export function useMentions() {
  const { unreadMentions, refreshMentions } = useMentionsFeed()
  return { unreadMentions, refreshMentions }
}

/** Mark the mentions read while they are on screen; the badge follows at once. */
export function useMarkMentionsSeen(onScreen: boolean) {
  const { unreadMentions } = useMentionsFeed()
  useEffect(() => {
    if (!onScreen || unreadMentions === 0) return
    api.markMentionsRead()
      .then(() => window.dispatchEvent(new Event('flux:mentions')))
      .catch(() => {})   // refused write: the badge stays, the next opening tries again
  }, [onScreen, unreadMentions])
}
