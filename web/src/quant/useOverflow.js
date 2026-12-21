import { useEffect, useState } from 'react'

export default function useOverflow(ref, mediaQuery) {
  const [overflow, setOverflow] = useState(false)

  useEffect(() => {
    const region = ref.current
    const media = window.matchMedia(mediaQuery)
    const measure = () => setOverflow(media.matches && region.scrollWidth > region.clientWidth + 1)
    const observer = new ResizeObserver(measure)
    observer.observe(region)
    observer.observe(region.querySelector('table'))
    media.addEventListener('change', measure)
    return () => {
      observer.disconnect()
      media.removeEventListener('change', measure)
    }
  }, [ref, mediaQuery])

  return overflow
}
