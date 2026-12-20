import { useCallback, useEffect, useState } from 'react'
import { platformApi, auth } from '../platformApi'

// Persistent login session check
export default function useSession() {
  const [user, setUser] = useState(null)
  const [checked, setChecked] = useState(false)
  const [expired, setExpired] = useState(false)

  useEffect(() => {
    const saved = auth.getUser()
    const token = auth.getToken()
    if (saved && token) {
      platformApi
        .me()
        .then((me) => setUser({ ...saved, ...me }))
        // An expired token is already cleared in lib/http.js: that is a real logout and the
        // login page has to say so. A short outage of the service or the database must not
        // log the user out as well.
        .catch((error) => {
          if (error?.expired || !auth.getToken()) setExpired(true)
          else setUser(saved)
        })
        .finally(() => setChecked(true))
    } else {
      setChecked(true)
    }
  }, [])

  const login = useCallback((next) => { setExpired(false); setUser(next) }, [])

  return { user, checked, expired, login, setUser, setExpired }
}
