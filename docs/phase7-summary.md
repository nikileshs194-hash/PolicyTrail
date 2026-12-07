# Phase 7 summary: UI and UX

Stack: React 19, TypeScript, Vite, react-three-fiber, gsap, lenis. The build is committed to
`src/policytrail/api/static`, so FastAPI serves the whole app and deployment needs no Node.
To change the UI: `cd ui && npm install && npm run build`.

## Built
- Home: giant serif wordmark overlapped by a 3D scene (six paper sheets, gold thread, travelling bead),
  scroll story through the six speeches, search with combobox suggestions.
- `/ask`: skeleton and cold-start message, timeline thread, Why? disclosure for "No mention", citation drawer
  (focus trap, Esc, prev/next, copy, original PDF page), filters, compare table, amounts table, receipt,
  Markdown export, print stylesheet, deep links.
- `/atlas` heatmap, `/accuracy` (measured numbers with CIs, from `GET /api/evaluation`), Ctrl/Cmd K palette.
- New API: `/api/themes`, `/api/speeches`, `/api/source/{speech}/{sha}.pdf`, `/api/evaluation`, SPA fallback.

## Verified
- 301 Python tests pass, ruff clean. `tests/test_phase7_api.py` covers the endpoints, SPA fallback and path traversal.
- Browser (built-in): home hero and story, ask (mention, refusal, fake paragraph), citation drawer
  (Esc restores focus, PDF opens), atlas, accuracy, 375 px layout without horizontal scroll.
- Fixed during testing: textures missing on sheets, camera too close, horizontal overflow on mobile.

## Not verified
- Lighthouse scores, Playwright suite, real screen readers, Safari/Firefox, live Groq generation.
- Rate-limit (429) and server-down screens were not exercised in the browser (API 429 is covered by tests).
- Story-progress dots overlap the wordmark on very small screens.
