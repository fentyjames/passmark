# Homepage Hero Carousel & Background Configuration (`/admin-tools/hero-images/`)

Admin-managed background carousel and colour settings for the public PassMark Online homepage hero (`<section class="hero" id="hero">` in `templates/index.html`).

---

## 1. Overview

- **Who can manage it:** Super administrators (`superadmin` / `is_superuser`) and platform-wide administrators (`role == 'admin'` with no institution `organization_id`, checked via `apps.accounts.permissions.is_platform_staff`). Institution-scoped admins, teachers, auditors, parents, and students receive `403 Forbidden`.
- **Pictures:** Active pictures crossfade behind the hero text with a gentle zoom and a theme-tinted scrim so white hero typography and CTAs remain readable across light, dark, and high-contrast themes.
- **Background colour:** `Default` (the theme's `--t-hero` gradient), `Solid colour`, or `Gradient` with optional slow drift. Shown when no picture is active and behind pictures while they load.
- **Captions:** Each picture can carry a short public caption (`<= 120` characters), displayed as a bottom pill synchronized with the active slide. A master `Show captions on the homepage` toggle hides all captions without deleting them.
- **Zero-impact default:** With the master switch off, or zero active pictures, and background style set to `Default`, the homepage renders `<section class="hero" id="hero">` with no carousel scripts or custom inline styles.

---

## 2. Files

| Layer | File | Purpose |
|---|---|---|
| Models | `apps/core/models.py` | `HeroBackgroundImage`, `HeroCarouselConfig` (singleton, `pk=1`) |
| Migrations | `apps/core/migrations/0003_hero_background_images.py`, `0004_hero_background_colours.py`, `0005_hero_captions.py` | Tables, background colour fields, and caption columns |
| Service | `apps/core/hero_services.py` | Upload validation, `<=1920px` WebP optimisation, WCAG `>=4.5:1` contrast checks, cached `get_hero_slides()`, cache-busting signals |
| Views | `apps/core/hero_views.py` | Management page + POST JSON endpoints (`platform_admin_page`) |
| Signals hook | `apps/core/apps.py` | `CoreConfig.ready()` imports `hero_services` |
| URLs | `config/urls.py` | `/admin-tools/hero-images/...` routes |
| Homepage | `apps/core/views.py` (`_home_hero()`, `home_view()`), `templates/index.html` | Context `hero` + carousel/caption markup |
| Public CSS | `templates/partials/public_head.html`, `templates/index.html` | `.hero--carousel`, `.hero--custom`, `.hero--animated` |
| Public JS | `static/js/hero-carousel.js` | Crossfade rotation, post-load lazy fetching, Pause/Play, Data Saver & reduced-motion guards |
| Admin console | `templates/admin_tools/hero_images.html` | Alpine `heroImagesAdmin()`, upload dropzone, preview, list/card views, edit dialog |
| Navigation | `templates/base.html`, `apps/core/quick_links.py` | Sidebar (`Security & System`), topbar (`Platform Admin`), and dashboard quick links |
| Tests | `apps/core/tests/test_hero_images.py` | Access gates, upload/WebP/SHA-256 validation, colour contrast, captions, reorder, audit log, and `/` rendering |

---

## 3. Data Model

### `HeroBackgroundImage` (`hero_background_images`)
- `id`: UUID primary key
- `image`: Original validated upload (`media/hero_backgrounds/<uuid>.<ext>`)
- `display_image`: Optimised WebP derivative (`<= 1920px` wide, `media/hero_backgrounds/display/<uuid>.webp`)
- `title`, `description`: Admin-only labels (`alt=""` on public decorative background slides)
- `caption`: Public one-line caption (`<= 120` chars; blank = no caption)
- `display_order`: 1-based ordering index
- `is_active`: Shown on the homepage when `True`
- `is_deleted`: Soft-delete flag
- `file_size`, `display_size`, `width`, `height`, `checksum` (SHA-256 duplicate guard)
- `created_by`, `created_at`, `updated_at`

### `HeroCarouselConfig` (`hero_carousel_config`, singleton `pk=1`)
- `enabled`: Master switch for background pictures (default `True`)
- `interval_seconds`: One of `(4, 6, 8, 10, 15)`, default `6`
- `bg_mode`: `'default' | 'solid' | 'gradient'` (default `'default'`)
- `solid_color`, `gradient_start`, `gradient_end`: Validated `#rrggbb` with `>= 4.5:1` contrast against `#ffffff`
- `gradient_angle`: One of `(90, 135, 160, 180)`, default `160`
- `gradient_animate`: Gentle background drift toggle (default `True`)
- `show_captions`: Master switch for slide captions (default `True`)

All mutations write tamper-evident hash-chained entries via `apps.accounts.audit_chain.record_admin_action()` (`HERO_IMAGE_UPLOAD`, `HERO_IMAGE_UPDATE`, `HERO_IMAGE_SHOW`, `HERO_IMAGE_HIDE`, `HERO_IMAGE_DELETE`, `HERO_IMAGE_REORDER`, `HERO_CAROUSEL_SETTINGS`).

---

## 4. Endpoints

All endpoints require `is_platform_staff(user)`. Unauthenticated `GET` redirects to `/login/`; unauthorized users receive `403`. Mutations are `POST`-only, require CSRF, and return errors in the standard `{detail, status_code, error_type}` envelope for `AlDialog.apiError`.

| Method & Path | Purpose |
|---|---|
| `GET /admin-tools/hero-images/` | Management console (`hero_state` serialized via `json_script`) |
| `POST /admin-tools/hero-images/upload/` | Multi-file `images` upload via `Auth.apiFetch` / `AlUpload`; returns `{created, errors, duplicates}` (`201` if any added) |
| `POST /admin-tools/hero-images/reorder/` | `order` comma-separated UUIDs (or `order[]`); updates `display_order` and clears cache |
| `POST /admin-tools/hero-images/settings/` | Updates `enabled`, `interval_seconds`, `show_captions`, `bg_mode`, colours, `gradient_angle`, `gradient_animate` |
| `POST /admin-tools/hero-images/<uuid:pk>/update/` | Updates `title`, `description`, `caption`, and optional replacement `image` |
| `POST /admin-tools/hero-images/<uuid:pk>/toggle/` | Toggles or sets `is_active` (`value=true|false`) |
| `POST /admin-tools/hero-images/<uuid:pk>/delete/` | Soft-deletes the picture (`is_deleted=True, is_active=False`) |

---

## 5. Validation, Accessibility & Performance

- **Upload security:** Accepts `.jpg`, `.jpeg`, `.png`, `.webp` only (SVG strictly rejected), `<= 10 MB`, verified with Pillow (`verify()` + format check), minimum width `800px`, up to `20` files per batch, deduplicated by SHA-256 checksum, stored under random UUID filenames, and scanned by ClamAV when upload scanning is enabled.
- **Colour safety:** Only normalized `#rrggbb` or `linear-gradient(<angle>deg, #a 0%, #b 100%)` values with WCAG AA `>= 4.5:1` contrast against white are accepted and emitted into `--hero-custom`. High Contrast theme (`[data-theme="contrast"]`) always forces a solid black hero background.
- **Bandwidth & motion:** Only slide 1 carries `src` in initial HTML; remaining slides use `data-src` and load after `window.load`. On Data Saver or 2G connections (`navigator.connection`), extra slides are never downloaded and rotation controls hide. Under `prefers-reduced-motion: reduce` or `html[data-motion="reduce"]`, rotation starts paused and zoom/crossfade animations are disabled.
- **Caching:** `get_hero_slides()` caches under `hero_slides_v3` (`300s` TTL) and automatically invalidates via `post_save` / `post_delete` signals (plus explicit `clear_cache()` after bulk `QuerySet.update()` in reorder).

---

## 6. Testing

```powershell
.\venv\Scripts\python.exe -m pytest apps/core/tests/test_hero_images.py -q
```

---

## How-to video (floating homepage box)

The **How-to video** section of `/admin-tools/hero-images/` uploads one MP4/WEBM (up to 100 MB) that the homepage shows in a floating box at the bottom corner. On phones and tablets (up to 1080px wide) the button and player sit in the hero under the main buttons instead (`#guide-video-slot`), so they never cover the page.

- Code: `apps/core/guide_video.py` (validation, views), `GuideVideoConfig` (singleton), `templates/partials/guide_video.html` (box), tests in `apps/core/tests/test_guide_video.py`. Uploads, settings and removal are audited (`GUIDE_VIDEO_*`).
- No video, the switch off, or a missing file: no box.
- The box starts as a small "Watch how it works" button (always on phones; on computers unless **Start open** is on). The visitor's choice is kept in `localStorage` (`al-guide-video`). The video is not downloaded until the box is open.
- Uploads go through the virus scanner, so they fail with 503 while ClamAV is switched on but unreachable (`docs/clamav.md`).
- Sample video: `docs/videos/passmark-how-to-use.mp4`.
