import { useEffect, useRef, useState } from 'react'

const FORMATS = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus']
const MAX_SECONDS = 90

/** Records one spoken question. The microphone is released as soon as the recording stops. */
export function useRecorder(onDone: (audio: Blob) => void, onProblem: (text: string) => void) {
  const [recording, setRecording] = useState(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const timer = useRef(0)
  const starting = useRef(false)
  const alive = useRef(true)

  const stop = () => { if (recorder.current?.state === 'recording') recorder.current.stop() }
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false; stop() }
  }, [])

  const start = async () => {
    if (starting.current || recorder.current?.state === 'recording') return
    if (!navigator.mediaDevices || !window.MediaRecorder) return onProblem('This browser cannot record sound. Please type your question.')
    starting.current = true
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const release = () => stream.getTracks().forEach(track => track.stop())
      if (!alive.current) return release()
      const mimeType = FORMATS.find(format => MediaRecorder.isTypeSupported(format))
      const current = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 48_000 })
      const parts: Blob[] = []
      current.ondataavailable = event => parts.push(event.data)
      current.onstop = () => {
        clearTimeout(timer.current)
        release()
        if (!alive.current) return
        setRecording(false)
        onDone(new Blob(parts, { type: current.mimeType }))
      }
      recorder.current = current
      current.start()
      setRecording(true)
      timer.current = window.setTimeout(stop, MAX_SECONDS * 1000)
    } catch {
      onProblem('TeamMind may not use the microphone. Allow it in your browser, or type your question.')
    } finally {
      starting.current = false
    }
  }
  return { recording, start, stop }
}
