# Install the App (`/install/`)

PassMark Online is an installable web app (manifest: `static/manifest.webmanifest`,
controller: `static/js/al-pwa-install.js`). There is no app-store build; students and
parents install it from the browser.

## Where people find it

| Surface | What |
|---|---|
| `/install/` (public, shareable) | **Install the app** button, step-by-step guides for Android, iPhone/iPad and computers (the visitor's device is highlighted and listed first), copy-link and WhatsApp share |
| Public header | **Install app** link (desktop nav + mobile menu) |
| Signed-in sidebar | **Install the app** link under *FAQ & Help* |
| Dashboard | Install card (`[data-pwa-install-card]`, `hidden` until the browser can install) and an **Install the app** quick link |

Everything marked `data-hide-when-installed` disappears inside the installed app
(`html.pwa-standalone`, set by `al-pwa-install.js`).

## How the button behaves

1. **Browser fired `beforeinstallprompt`** → the native one-tap install window opens.
2. **iPhone / iPad** → a dialog with the Safari *Share → Add to Home Screen* steps.
3. **Anything else** → scrolls to the steps for this device on `/install/`, or opens
   `/install/` from other pages. The script never uses a blocking `alert()`.

## Known limit: no one-tap prompt on Chrome/Edge

`templates/sw.js` is a self-unregistering clean-up worker with no `fetch` handler
(online-first, legacy offline caches evicted). Chrome still lists the app under
*⋮ → Install app* without a service worker (Chrome 108+ mobile, 112+ desktop), but
its **automatic install prompt** (`beforeinstallprompt`) still needs a service worker
with a real `fetch` handler. Until one exists, Android/desktop users follow the
menu steps on `/install/`; the dashboard install card shows only on iPhone/iPad.

Tests: `tests/test_pwa_install_page.py`.
