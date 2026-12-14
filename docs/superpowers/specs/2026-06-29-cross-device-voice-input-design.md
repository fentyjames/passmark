# Cross-Device Voice Input — AI Tutor + Chat

**Date:** 2026-06-29
**Status:** Approved design
**Scope:** Front-end only. No backend, no new endpoints, no migrations.

## Goal

Make microphone capture work reliably across smartphones, tablets, and desktops for
both voice surfaces, using native browser APIs (`getUserMedia`, `MediaRecorder`,
Web Speech). Add proper permission handling, real-time capture feedback, clear error
states, and graceful fallback for insecure contexts, denied permissions, and missing
devices — with consistent, touch-friendly UX across platforms.

Two products, two intentionally different jobs:

- **AI Tutor** — voice is **dictation → text** for the local Ollama LLM. There is no
  server-side transcription backend (no Whisper/Vosk), and adding one is out of scope.
  So voice stays speech-to-text; the work is hardening it to be permission-gated and
  cross-device, with a real mic-activity meter and fallback UI.
- **Chat `/chat/`** — voice/video are **recorded media messages** (`MediaRecorder` →
  file attachment), already working. The work is hardening: capability detection,
  granular permission errors, and mobile-optimized controls. The capture pipeline is
  **preserved**, not rewritten.

## Current state (baseline)

- `static/js/al_voicebar.js` → `window.AlVoiceBar`:
  - `start(waveEl, {onTick,onTranscript,onEnd,lang})` — runs Web Speech (`SpeechRecognition`)
    for dictation with a **synthesised** waveform (no `getUserMedia`, so no second prompt).
  - `visualize(waveEl, {stream})` — real AnalyserNode level meter; used by Chat.
  - `supported` (SpeechRecognition present), `fmt(seconds)`.
- **AI Tutor** (3 surfaces — pop-out window `static/js/ai_tutor.js` + `templates/partials/ai_tutor_window.html`;
  `/ai-tutor/` page `templates/ai_tutor/chat.html` `aiChat()`; context panel
  `templates/partials/context_panel.html` `contextPanel()` ai-prefixed):
  - Each has `recording` / `recSecs` / `_voice` / `recTime` state, a `sttSupported` getter,
    and `voiceStart()`/`voiceConfirm()`/`voiceCancel()` calling `AlVoiceBar.start`.
  - Mic button is `x-show="sttSupported"` → on unsupported browsers (Firefox) it is **hidden
    silently**, no explanation. No permission gate, no real meter, no error surface; a denied
    permission or recognition error just ends the bar quietly.
- **Chat** (`templates/chat/index.html` `chatApp()`): `startRec`/`stopRec`/`cancelRec`/
  `_finishRec`/`teardownRec`. `startRec` calls `getUserMedia`, on failure shows **one generic**
  toast ("Microphone/camera access was denied."). No capability gate before showing the record
  buttons; no distinction between denied / no-device / insecure / unsupported; `MediaRecorder`
  presence not guarded before construction (mime type already has an `isTypeSupported` fallback).

## Design

### 1. Shared layer — `static/js/al_voicebar.js`

Add capability + error helpers reused by **both** products (single source of truth for copy):

| API | Behaviour |
|-----|-----------|
| `AlVoiceBar.secure` | `window.isSecureContext` (https or localhost). |
| `AlVoiceBar.canRecord` | `secure && navigator.mediaDevices?.getUserMedia && window.MediaRecorder` — true when real media recording is possible. |
| `AlVoiceBar.classifyError(err)` | maps a `getUserMedia` rejection to a kind: `NotAllowedError`/`SecurityError` → `'denied'`, `NotFoundError`/`OverconstrainedError`/`DevicesNotFoundError` → `'nodevice'`, else `'generic'`. |
| `AlVoiceBar.errorText(kind)` | user-facing copy for `'unsupported'`/`'insecure'`/`'denied'`/`'nodevice'`/`'generic'`. Accepts an optional `{ media:'mic'\|'av' }` so Chat can say "microphone/camera". |

`AlVoiceBar.supported`, `fmt`, and `visualize` are unchanged. `visualize` stays Chat's meter.

### 2. `AlVoiceBar.start()` — permission-gated dictation (AI Tutor)

New async flow (the returned session handle is still synchronous so callers keep
`confirm()`/`cancel()`):

1. **Capability gate.** If no `SpeechRecognition` → `onError('unsupported')`. If not
   `secure` → `onError('insecure')`. No bar; return a no-op session.
2. **Permission gate.** `await getUserMedia({audio:true})`. On rejection →
   `onError(classifyError(err))` and stop. (This is the explicit, catchable prompt.)
3. **On grant.** Fire `onReady()`. Drive a **real** AnalyserNode meter off the granted
   stream (reusing the `visualize` internals — replaces the synthesised waveform). Start
   `SpeechRecognition` (continuous, interim results) for the transcript; `onTranscript`
   and the meter surge on speech as today.
4. **On finish** (`confirm`/`cancel`/`auto`). Stop recognition, stop the analyser + close
   its AudioContext, **and stop all getUserMedia tracks** so the OS mic indicator clears.
   Fire `onEnd(reason, text)` as today.

New callbacks: `onReady()`, `onError(kind)`. Contract: a **pre-recording** failure fires
`onError` only (never `onEnd`); a normal session fires `onEnd`. Callers reset their state in
both `onError` and `onEnd`.

### 3. AI Tutor — the 3 surface components

Each component (same shape):

- Add `voiceState` (`'idle' | 'requesting' | 'recording'`) and `voiceErr` (string).
- `voiceStart()`:
  - If `!sttSupported` → set `voiceErr = AlVoiceBar.errorText('unsupported')`; no bar.
  - Else set `recording = true`, `voiceState = 'requesting'`, clear `voiceErr`, and call
    `AlVoiceBar.start($refs.wave, { onReady, onTick, onTranscript?, onError, onEnd })`.
    - `onReady` → `voiceState = 'recording'`.
    - `onError(kind)` → `recording = false`, `voiceState = 'idle'`, restore the draft
      (`this._recBase`), set `voiceErr = AlVoiceBar.errorText(kind)`.
    - `onEnd` → existing confirm/cancel/send logic (unchanged).
- `voiceErr` auto-clears on the next `@input` / focus of the textarea.

Templates (`ai_tutor_window.html`, `chat.html`, `context_panel.html`):

- Mic button is **always rendered**. When `!sttSupported`, render it muted/disabled
  (`.al-comp-mic.is-unsupported`); a tap sets the unsupported `voiceErr` instead of the
  button silently not existing.
- New inline notice element below the pill: `.al-comp-note` bound to `voiceErr`
  (`aria-live="polite"`, dismissible/auto-clearing).
- Record bar shows a **"Allow microphone…"** hint while `voiceState === 'requesting'`
  (in place of the timer; dot softened), then the live meter + `m:ss` timer on `recording`.

### 4. Chat `/chat/` — harden the existing pipeline (capture preserved)

- **Capability gate.** Gate the 🎤/🎥 record entries on `AlVoiceBar.canRecord`. When false,
  disable them and show a short note (`AlVoiceBar.errorText('insecure')` for an insecure
  context, or `'unsupported'`). Covers insecure context, no `MediaRecorder`, no `getUserMedia`.
- **Granular errors.** In `startRec`, replace the single toast with
  `AlVoiceBar.classifyError(err)` → `errorText(kind, {media:'av'})`, and guard
  `window.MediaRecorder` absence before constructing the recorder.
- **Mobile / touch.** Audit the inline record bar (`.al-rec.al-rec-inline`), the video
  `recPreview`, and the ＋Add menu so controls are ≥44px on coarse pointers and reflow at
  narrow widths.
- **Unchanged:** durations (`REC_MAX_AUDIO`/`REC_MAX_VIDEO`), mime `isTypeSupported`
  fallback, the `addFiles` upload path, and the `AlVoiceBar.visualize` meter.

### 5. CSS — `static/css/al-voicebar.css`

- `.al-comp-note` — small wrapping inline message under the pill (theme tokens, muted/warn).
- `.al-comp-mic.is-unsupported` (and `:disabled`) — muted styling.
- `.al-rec.is-requesting` — subtle requesting state.
- `@media (pointer:coarse)` — bump `.al-comp-mic` / `.al-comp-send` / `.al-rec-btn` to ≥44px;
  ensure the record bar fits narrow widths. Shared by both products.

### 6. Shared fallback matrix

| Kind | Condition | Message |
|------|-----------|---------|
| `unsupported` | Browser lacks the API (e.g. Firefox has no `SpeechRecognition`; no `MediaRecorder`) | "Voice input isn't supported in this browser — please type your message." |
| `insecure` | Not a secure context (served over non-HTTPS, non-localhost) | "Voice input needs a secure (HTTPS) connection." |
| `denied` | Permission blocked / denied | "Microphone access is blocked. Allow it in your browser settings, then try again." |
| `nodevice` | No microphone / camera present | "No microphone found. Please type your message instead." (Chat: microphone/camera) |
| `generic` | Any other error | "Couldn't start recording. Please try again or type your message." |

## Files touched

- `static/js/al_voicebar.js` — shared capability/error helpers; `start()` permission gate + real meter.
- `static/js/ai_tutor.js` — pop-out window component (`voiceState`/`voiceErr`, onReady/onError).
- `templates/ai_tutor/chat.html` — `aiChat()` component + composer markup.
- `templates/partials/context_panel.html` — `contextPanel()` (ai-prefixed) + composer markup.
- `templates/partials/ai_tutor_window.html` — mic/fallback/requesting markup.
- `templates/chat/index.html` — `chatApp()` capability gate + granular errors + mobile controls.
- `static/css/al-voicebar.css` — note, unsupported mic, requesting state, coarse-pointer targets.
- `templates/base.html` — asset `?v=` bumps (al_voicebar.js, ai_tutor.js, css).
- `docs/chat_composer_voice_bar.md` — document the new behaviour.
- `voice_input_verify.py` — new smoke suite.

## Verification

- `manage.py check` — clean.
- New `voice_input_verify.py` (Playwright, headless), covering both products:
  - **AI Tutor ×3 surfaces:** unsupported (delete `SpeechRecognition`) → note shown, no bar;
    denied (stub `getUserMedia` to reject `NotAllowedError`) → bar closes, draft restored,
    note shown; happy (stub `SpeechRecognition` + fake `getUserMedia` stream) → requesting →
    ready → confirm sends the transcript; renders at a mobile viewport width.
  - **Chat:** capability gate disables the record buttons when `canRecord` is false
    (stub it off) with a note; denied path shows the specific message; happy path
    (stub `getUserMedia` + `MediaRecorder`) records and attaches; renders at mobile width.
- Real iOS/Android hardware cannot run on this machine — a manual cross-device pass is
  documented (not automated). Existing `chat_media_verify.py` left intact.
- ⚠️ `base.html` edited → restart the dev server (template cache) and hard-refresh once.

## Trade-offs / notes

- The AI Tutor now triggers **one real mic-permission prompt** and shows the OS "mic in use"
  indicator during dictation — the deliberate cost of true permission handling + a real meter
  (the previous synthesised waveform avoided this).
- Concurrent mic use (`getUserMedia` meter + `SpeechRecognition`) is fine on Chromium; if a
  browser conflicts, the meter degrades gracefully (recognition still drives the transcript).
- **Playback** is intentionally out for the AI Tutor (dictation keeps no audio). Chat playback
  already exists via the attached media message.
- No server-side transcription is added; the AI Tutor remains dependent on the browser's Web
  Speech API where present, with the fallback matrix covering everywhere it is absent.
