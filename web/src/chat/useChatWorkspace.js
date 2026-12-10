import { useEffect, useRef, useState } from 'react'
import { CHAT_LIMIT, MESSAGE_LIMIT, restoreChat } from './history'
import { auth } from '../platformApi'

const newConversation = () => ({ id: crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`, title: '新对话', messages: [], draft: '' })

// Tab-local, account-scoped history. Never persist tokens or mix different users' chats.
export default function useChatWorkspace() {
  const key = `radar:chats:${auth.getUser()?.user_id ?? 'anonymous'}`
  const [workspace, setWorkspace] = useState(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(key))
      if (saved?.version === 1 && saved.chats?.length && saved.chats.every((c) =>
        typeof c.id === 'string' && Array.isArray(c.messages))) {
        return { ...saved, active: saved.chats.some((c) => c.id === saved.active) ? saved.active : saved.chats[0].id }
      }
    } catch { /* Storage can be unavailable or contain an older format. */ }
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
  const [storageError, setStorageError] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => {
      try { sessionStorage.setItem(key, JSON.stringify(workspace)); setStorageError(false) }
      catch { setStorageError(true) }
    }, 300)
    return () => clearTimeout(timer)
  }, [key, workspace])
  useEffect(() => () => {
    // Flush once on unmount; do not serialize the whole history on every token.
    try { sessionStorage.setItem(key, JSON.stringify(latestRef.current)) } catch { /* Best effort on unmount. */ }
  }, [key])
  const chat = workspace.chats.find((c) => c.id === workspace.active)
  const update = (field, value) => setWorkspace((w) => ({ ...w, chats: w.chats.map((c) =>
    c.id === chat.id ? { ...c, [field]: typeof value === 'function' ? value(c[field]) : value } : c) }))
  return {
    chat, chats: workspace.chats, storageError,
    setMessages: (value) => update('messages', (messages) =>
      (typeof value === 'function' ? value(messages) : value).slice(-MESSAGE_LIMIT)),
    setInput: (value) => update('draft', value),
    select: (id) => setWorkspace((w) => ({ ...w, active: id })),
    create: () => {
      if (workspace.chats.length >= CHAT_LIMIT) {
        const oldest = workspace.chats.at(-1)
        if (!window.confirm(`已保留最近 ${CHAT_LIMIT} 个对话。新建后将移除本标签页中的「${oldest.title}」${oldest.draft ? '及未发送的草稿' : ''}，继续吗？`)) return false
      }
      if (workspace.chats.length >= CHAT_LIMIT - 1) setRemoved(null)
      const next = newConversation()
      setWorkspace((w) => ({ ...w, active: next.id, chats: [next, ...w.chats].slice(0, CHAT_LIMIT) }))
      return true
    },
    rename: (title) => update('title', title),
    removed,
    remove: (id) => {
      const index = workspace.chats.findIndex((c) => c.id === id)
      if (index < 0) return
      const item = workspace.chats[index]
      if (item.draft && !window.confirm('这个对话里有未发送的草稿。一起删除吗？')) return
      const placeholder = workspace.chats.length === 1 ? newConversation() : null
      setRemoved({ item, index, wasActive: workspace.active === id, placeholderId: placeholder?.id })
      setWorkspace((w) => {
        const chats = placeholder ? [placeholder] : w.chats.filter((c) => c.id !== id)
        return { ...w, chats, active: w.active === id ? chats[0].id : w.active }
      })
    },
    undo: () => {
      if (!removed) return
      setWorkspace((w) => restoreChat(w, removed))
      setRemoved(null)
    },
  }
}
