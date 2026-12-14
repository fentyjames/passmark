# static/vendor — self-hosted third-party files

Served from the LAN server so the app works on a device that has never had
internet. Nothing in templates/ or static/js/ may load from a CDN
(tests/test_self_hosted_vendor.py). The document viewers are lazy-loaded, so
their ~3.9 MB costs nothing until a lesson of that type is opened. Each file is byte-identical to the CDN build named below; the version
is in the filename so a new version is a new URL (no stale cache).

| File | Source | Licence |
|---|---|---|
| `alpinejs-3.17.5.min.js` | `alpinejs@3.17.5/dist/cdn.min.js` (jsDelivr) | MIT |
| `htmx-1.9.12.min.js` | `htmx.org@1.9.12/dist/htmx.min.js` (unpkg) | 0BSD |
| `marked-15.0.12.min.js` | `marked@15.0.12/marked.min.js` (jsDelivr) | MIT |
| `marked-12.0.2.min.js` | `marked@12.0.2/marked.min.js` (jsDelivr) — Labs | MIT |
| `dompurify-3.4.17.min.js` | `dompurify@3.4.17/dist/purify.min.js` (jsDelivr) — replaces the old `static/js/vendor/purify.min.js` 3.1.6 | Apache-2.0 / MPL-2.0 |
| `highlight-11.9.0/` | `highlight.js/11.9.0` (cdnjs): `highlight.min.js`, `languages/r.min.js`, `styles/github-dark.min.css` | BSD-3-Clause |
| `pdfjs-3.11.174/` | `pdf.js/3.11.174` (cdnjs): `pdf.min.js`, `pdf.worker.min.js` — PDF lessons (HD tier) + PDF pop-up | Apache-2.0 |
| `epubjs-0.3.93.min.js` | `epubjs@0.3.93/dist/epub.min.js` (jsDelivr) — e-book lessons | BSD-2-Clause |
| `jszip-3.10.1.min.js` | `jszip/3.10.1` (cdnjs) — needed by epub.js and docx-preview | MIT or GPL-3.0 (dual; used under MIT) |
| `docx-preview-0.3.2.min.js` | `docx-preview@0.3.2/dist/docx-preview.min.js` (jsDelivr) — Word | Apache-2.0 |
| `pptx-preview-1.0.2.umd.js` | `pptx-preview@1.0.2/dist/pptx-preview.umd.js` (jsDelivr) — PowerPoint pop-out | ISC |
| `xlsx-0.18.5.full.min.js` | `xlsx@0.18.5/dist/xlsx.full.min.js` (jsDelivr) — Excel preview | Apache-2.0 |
| `katex-0.16.11/` | `katex@0.16.11` (npm): `dist/katex.min.js`, `dist/katex.min.css`, `dist/contrib/auto-render.min.js`, `dist/fonts/*.woff2` (woff/ttf fallbacks left out; every supported browser takes woff2) — maths in exam questions, loaded on demand by `static/js/al-math.js` | MIT |
| `sweetalert2.all.min.js`, `labs/` | pre-existing | see file headers |

To upgrade: download the new exact version under a new filename, update the
`<script>`/`<link>` tags and the `APP_SHELL` list in `templates/sw.js`, bump
`CACHE` there, and delete the old file.
