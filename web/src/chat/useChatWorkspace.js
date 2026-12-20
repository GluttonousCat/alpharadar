import { useEffect, useRef, useState } from 'react'
import { CHAT_LIMIT, MESSAGE_LIMIT, restoreChat } from './history'
import { auth } from '../platformApi'
import { draftRecovery } from '../lib/storage'
import useConfirm from '../components/useConfirm'

const newConversation = () => ({ id: crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`, title: '新对话', messages: [], draft: '' })

// Browser-local, account-scoped history: it survives closing the tab, never persists tokens
// and never mixes different users' chats.
export default function useChatWorkspace() {
  const [key] = useState(() => `radar:chats:${auth.getUser()?.user_id ?? 'anonymous'}`)
  const [confirm, confirmDialog] = useConfirm()
  const [workspace, setWorkspace] = useState(() => {
    const drafts = draftRecovery.drafts.get(key)
    try {
      const saved = JSON.parse(localStorage.getItem(key))
      if (saved?.version === 1 && saved.chats?.length && saved.chats.every((c) =>
        typeof c.id === 'string' && Array.isArray(c.messages))) {
        if (drafts) {
          saved.chats = saved.chats.map((chat) => ({ ...chat, draft: drafts.find((d) => d.id === chat.id)?.draft ?? chat.draft }))
          for (const draft of drafts) if (!saved.chats.some((c) => c.id === draft.id)) saved.chats.unshift({ ...draft, messages: [] })
        }
        return { ...saved, active: saved.chats.some((c) => c.id === saved.active) ? saved.active : saved.chats[0].id }
      }
    } catch { /* Storage can be unavailable or contain an older format. */ }
    if (drafts?.length) return { version: 1, active: drafts[0].id, chats: drafts.map((d) => ({ ...d, messages: [] })) }
    const chat = newConversation()
    return { version: 1, active: chat.id, chats: [chat] }
  })
  // Keep undo data in memory only. The persisted history reflects the deletion immediately.
  const [removed, setRemoved] = useState(null)
  useEffect(() => {
    if (!removed) return
    const timer = setTimeout(() => setRemoved(null), 12000)
    return () => clearTimeout(timer)
  }, [removed])
  const latestRef = useRef(workspace)
  latestRef.current = workspace
  const [storageError, setStorageError] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        localStorage.setItem(key, JSON.stringify(workspace))
        draftRecovery.persisted = true
        draftRecovery.drafts.delete(key)
        setStorageError('')
      } catch {
        // The quota is finite and answers carry tables: drop the oldest other conversations
        // until the newest work fits, instead of losing everything on the next reload.
        const oldestFirst = workspace.chats.filter((c) => c.id !== workspace.active && !c.queued).reverse()
        let dropped = 0
        let saved = false
        while (!saved && dropped <= oldestFirst.length) {
          const gone = new Set(oldestFirst.slice(0, dropped))
          try {
            localStorage.setItem(key, JSON.stringify({ ...workspace, chats: workspace.chats.filter((c) => !gone.has(c)) }))
            saved = true
          } catch { dropped += 1 }
        }
        draftRecovery.persisted = saved
        if (saved) draftRecovery.drafts.delete(key)
        setStorageError(saved ? '浏览器存储空间不足，已移除最早的对话以保留最新记录。' : '浏览器存储不可用，对话仅在本页面保留')
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [key, workspace])
  useEffect(() => {
    // Flush the latest queue claim on navigation/reload as well as unmount, so a
    // replay cannot reuse the queue from the preceding debounce window.
    const flush = () => {
      const current = latestRef.current
      // Keep only unsent drafts across 401 when persistence fails.
      const activeFirst = [current.chats.find((c) => c.id === current.active), ...current.chats.filter((c) => c.id !== current.active)]
      draftRecovery.drafts.set(key, activeFirst.map(({ id, title, draft }) => ({ id, title, draft })))
      try {
        localStorage.setItem(key, JSON.stringify(current))
        draftRecovery.persisted = true
        draftRecovery.drafts.delete(key)
      } catch { draftRecovery.persisted = false }
    }
    window.addEventListener('pagehide', flush)
    window.addEventListener('auth:expired', flush)
    return () => { window.removeEventListener('pagehide', flush); window.removeEventListener('auth:expired', flush); flush() }
  }, [key])
  const chat = workspace.chats.find((c) => c.id === workspace.active)
  // Publish locally before React renders so a terminal frame and a queued send can
  // atomically claim the same conversation without reading a stale render closure.
  const publish = (transform) => {
    const next = transform(latestRef.current)
    latestRef.current = next
    setWorkspace(next)
  }
  const transformChat = (id, transform) => publish((w) => ({
    ...w, chats: w.chats.map((c) => c.id === id ? transform(c) : c),
  }))
  const updateChat = (id, field, value) => transformChat(id, (c) => ({
    ...c, [field]: typeof value === 'function' ? value(c[field]) : value,
  }))
  return {
    chat, chats: workspace.chats, storageError, dialog: confirmDialog,
    setMessages: (value) => updateChat(chat.id, 'messages', (messages) =>
      (typeof value === 'function' ? value(messages) : value).slice(-MESSAGE_LIMIT)),
    // An answer keeps streaming into its own conversation while the user reads another one.
    updateChat,
    transformChat,
    getChat: (id) => latestRef.current.chats.find((c) => c.id === id),
    setInput: (value) => updateChat(chat.id, 'draft', value),
    select: (id) => publish((w) => ({ ...w, active: id })),
    create: async () => {
      if (workspace.chats.length >= CHAT_LIMIT) {
        const oldest = workspace.chats.at(-1)
        if (oldest.queued || oldest.messages.at(-1)?.pending) return false
        const ok = await confirm({
          title: '新建对话',
          message: `本浏览器只保留最近 ${CHAT_LIMIT} 个对话。新建后会移除最早的「${oldest.title}」${oldest.draft ? '及未发送的草稿' : ''}。`,
          confirmLabel: '移除并新建',
          danger: true,
        })
        if (!ok) return false
      }
      if (workspace.chats.length >= CHAT_LIMIT - 1) setRemoved(null)
      const next = newConversation()
      publish((w) => ({ ...w, active: next.id, chats: [next, ...w.chats].slice(0, CHAT_LIMIT) }))
      return next.id
    },
    rename: (title) => updateChat(chat.id, 'title', title),
    removed,
    remove: async (id) => {
      const index = workspace.chats.findIndex((c) => c.id === id)
      if (index < 0) return
      const item = workspace.chats[index]
      if ((item.draft || item.queued) && !(await confirm({
        title: '删除对话',
        message: `「${item.title}」里有未发送的内容，一起删除吗？`,
        confirmLabel: '一起删除',
        danger: true,
      }))) return
      const placeholder = workspace.chats.length === 1 ? newConversation() : null
      setRemoved({ item, index, wasActive: workspace.active === id, placeholderId: placeholder?.id })
      publish((w) => {
        const chats = placeholder ? [placeholder] : w.chats.filter((c) => c.id !== id)
        return { ...w, chats, active: w.active === id ? chats[0].id : w.active }
      })
    },
    undo: () => {
      if (!removed) return
      publish((w) => restoreChat(w, removed))
      setRemoved(null)
    },
  }
}
