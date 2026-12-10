import { createContext, useContext } from 'react'

// A mounted workspace may be off-screen while the browser tab itself is visible.
export const PageVisibility = createContext(true)

export function usePageVisible() {
  return useContext(PageVisibility)
}
