# AI Tutor — Selectable TTS Voices (design)

Date: 2026-06-18
Status: Approved

## Goal

Let users pick a spoken-reply voice for the AI Tutor from four categories —
**Child Male (10–16), Child Female (10–16), Adult Male, Adult Female** — with
per-voice preview, persisted preference, and fully synchronised settings between
the floating popup window and the `/ai-tutor/` page.

## The core constraint

The Web Speech API (`speechSynthesis.getVoices()`) exposes only the voices
installed on the device (e.g. "Microsoft David", "Google UK English Female").
There is **no semantic child/adult voice category**. The four categories are
therefore delivered as **voice profiles**: each profile resolves to the best
available installed voice (matched by gender + name patterns) and is shaped with
`pitch`/`rate`. Child profiles = a real same‑gender voice pitched up and spoken
slightly faster. This makes the feature device-independent (req 8) and
extensible (req 10).

## Architecture

### Single shared controller — `window.AlTTS` (new `static/js/al_tts.js`)

One source of truth, loaded in `base.html` before `ai_tutor.js`. Owns:

- **`VOICE_PROFILES`** — a plain array of profile descriptors:
  `{ id, label, category, gender, age, lang, rate, pitch, match: [name-substrings] }`.
  Adding a voice or language = appending an entry. No structural change (req 10).
- **Settings** — `{ profileId, rate, pitch, volume }` (rate/pitch/volume are global
  multipliers applied on top of the profile so the user can fine-tune).
- **Voice resolution + fallback** (req 8): given a profile, find the first
  installed voice whose name matches `match[]` and gender; else the first voice in
  the requested lang; else the platform default. Always resolves to *something*,
  so all four cards always work ("always show all 4, simulate").
- **API**: `speak(text,{onstart,onend,onerror})`, `cancel()`, `preview(profileId)`,
  `setProfile/setRate/setPitch/setVolume`, `getState()`, `profiles()`.
- Handles async voice loading via the `voiceschanged` event.

### Two-way instant sync (reqs 5, 6)

The popup window and the page are **separate Alpine components in the same
document**, so a `storage` event does NOT fire between them. On every change
`AlTTS` dispatches a custom **`al:tts-change`** window event carrying the new
state; both panels listen and re-render immediately. `storage` events still cover
cross-tab sync. Both panels write only through `AlTTS` setters — they never hold
independent copies.

### Persistence — server + local cache (chosen)

- **localStorage** key `al_tts_prefs` — read synchronously on load for instant,
  offline-capable application in future sessions on the device.
- **Server** — new merge endpoint `GET/PUT /api/v1/users/ai-tts-prefs/` stores the
  settings object under `user.metadata['ai_tts']`, **merging** so it never clobbers
  other metadata keys (e.g. `demo`). On load, the controller reads localStorage
  immediately, then fetches the server copy; if present, the server copy wins and
  is mirrored back to localStorage. Saves are debounced and best-effort (offline =
  localStorage only). Added to `UserViewSet.get_permissions` `me` branch
  (`IsAuthenticated` + `IsActiveUser`).

### UI — voice selector (reqs 1, 2, 9)

A settings panel, rendered identically in the window and the page:

- **Voice cards** — a responsive grid of the four categories; each card shows an
  icon, label, the resolved device voice name (or "simulated"), a selected state,
  and a **▶ preview** button that speaks a short sample in that profile without
  changing the current selection.
- **Sliders** — Rate, Pitch, Volume, with live value readouts and a Reset.
- Keyboard-focusable, ARIA-labelled, mobile-friendly grid (reqs 7, 9). Matches the
  existing `.alai-*` design tokens in the window and Tailwind tokens on the page.

### Spoken replies (req 4)

Both `speakMessage()` implementations (window already has one; the page gains a
🔊 read-aloud button + method) delegate to `AlTTS.speak()`. Single voice path.

## Files

- NEW `static/js/al_tts.js`
- `apps/accounts/views.py` — `ai_tts_prefs` action + permission branch
- `templates/partials/ai_tutor_window.html` — ⚙ Voice chip + settings panel
- `static/js/ai_tutor.js` — settings panel state, delegate `speakMessage` to AlTTS,
  listen to `al:tts-change`; bump `?v=7`
- `templates/ai_tutor/chat.html` — read-aloud button + settings panel + AlTTS wiring
- `templates/base.html` — load `al_tts.js`; bump `ai_tutor.js?v=7`

## Testing

Extend `ai_tutor_verify.py` (Playwright): settings panel opens; four voice cards
render; preview button present and clickable; selecting a card persists to
`localStorage['al_tts_prefs']` and updates `AlTTS.getState().profileId`; an
`al:tts-change` listener fires; page read-aloud button exists; server round-trip
(`PUT` then `GET` `ai-tts-prefs` returns the saved object and `metadata.demo`
survives, asserted via API). Regression: `page_sweep.py`.

## Out of scope

Recording/custom uploaded voices; cloud neural TTS; word-level highlight karaoke.
