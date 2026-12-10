export const CHAT_LIMIT = 20
export const MESSAGE_LIMIT = 100

// Restoring a deleted conversation must not replace work started during the undo window.
export function restoreChat(workspace, removed) {
  const { item, index, placeholderId, wasActive } = removed
  const chats = workspace.chats.filter((c) => c.id !== placeholderId || c.draft || c.messages.length)
  if (chats.length >= CHAT_LIMIT || chats.some((c) => c.id === item.id)) return workspace
  chats.splice(index, 0, item)
  const active = wasActive && !chats.some((c) => c.id === workspace.active) ? item.id : workspace.active
  return { ...workspace, active, chats }
}
