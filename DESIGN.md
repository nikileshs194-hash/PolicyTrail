# PolicyTrail design system

Mode: Persuade on the home page, Operate on `/ask`, `/atlas` and `/accuracy`.

## Who it is for
A student, journalist or researcher on a deadline who needs what each Union Budget speech said about a
theme, with a paragraph they can quote and check. They do not want a chatbot; they want a trail they can
verify in under a minute.

## Visual world: kumkum and peacock (v2)
Rice paper, indigo-black ink, and the colours of Budget day: the vermilion cloth of the bahi-khata
folder, its marigold cord, and peacock teal for "mentioned". Light only. The hero follows the
reference reel's LUMEN frame: a giant ivory wordmark on a full-bleed vermilion plate, cut diagonally by
a real 3D object, here the bahi-khata itself, modelled in Blender (`ui/blender/bahi_khata.py`) with six
speech pages showing at its top edge. On scroll the plate fades, the folder shrinks to the start of the
trail, the six sheets come out of it onto a rising spiral, and the marigold thread draws itself through
them. The same thread becomes the vertical timeline on the results page. The State Emblem that the
real folder carries is left off on purpose; a plain guilloché medallion stands in.

| token | value | use |
|---|---|---|
| paper | `#f5eee4` | page |
| card | `#fcf8f2` | cards, drawer |
| ink | `#1c1a2b` | text (indigo-black) |
| kumkum / kumkum-ink | `#b8321f` / `#8e2414` | hero plate, folder cloth, accents; darker value for text |
| marigold / marigold-ink | `#e2a43a` / `#845508` | thread, cord, citation chips (text uses the darker value) |
| peacock | `#0e5c5a` | "mentioned" |
| on-khata | `#fcf1e3` | ivory text on the vermilion plate (5.6:1) |

CSS keeps the v1 variable names (`--oxblood`, `--gold`, `--sage`) mapped to these values.
Figma: "PolicyTrail design system" (colour variables, type and chip specimens, the 1440 hero frame).

Type: Instrument Serif (display), Newsreader (reading text, quotes), Schibsted Grotesk (UI). All
self-hosted through `@fontsource`; no external font requests.

### 3D assets
* `ui/blender/bahi_khata.py` builds the model headless: `blender -b -P ui/blender/bahi_khata.py -- ui/public/models`.
* It writes `bahi-khata.glb` (WebGL hero, served by PolicyTrail itself, no Draco, no CDN) and a PNG
  still, converted to `bahi-khata.webp`, which is the fallback when WebGL or motion is off.
* The web scene adds a woven-cloth normal map at runtime so the folder reads as fabric.

## Rules
- Status is never colour alone: text plus an icon. "No mention" cards carry a hatch pattern and a dashed bead.
- Every claim has a citation chip that opens the full paragraph, the quote highlighted, and the PDF page.
- One lighting gradient only (the key light on the hero plate); no other decorative gradients, no dark mode,
  no emoji, no fake numbers. Every figure comes from the API.
- Motion: expo-out, 150 to 900 ms, transform and opacity only. Reduced motion removes the scene, the smooth
  scroll and the reveal animations; the page still reads in full.
- 3D is progressive: no WebGL or reduced motion shows the Blender still of the folder instead.
- Story progress is six dashes that fill like a loading bar (kumkum for passed speeches, ink for the current one); each dash jumps to its speech. They appear only once the story starts, so they never sit on the wordmark.

## Inner pages: the editorial system
- **Masthead** on every inner page: a vermilion folio (01 Ask, 02 Atlas, 03 Evaluation, 404), an uppercase
  kicker, a display title with one italic kumkum phrase, a lede, and an ink rule with a marigold lead.
- **Speech strip** under every result: the six speeches on the marigold thread, a filled peacock bead with the
  paragraph count for a mention, a hollow dashed bead for "No mention", a marigold dot for low confidence.
  Each bead jumps to its card and moves focus to the card heading.
- **Cards**: numbered statements (01, 02…), a provenance line on each ("The speech's own words" or
  "Summary, AI-written and checked against the quote"), a marigold edge on low-confidence cards.
- **Atlas**: live filter, sort (most speeches, most paragraphs, A to Z), sticky header and theme column, a
  coverage column with six pips, an empty state that offers to search the typed text anyway.
- **Evaluation**: headline stat band with 95% rails, confusion matrices (out-of-fold, and the live AI run),
  guardrail tiles, numbered limits.
- **Footer** on every page: what PolicyTrail does not do, links, and the live index version and summary mode.
- Route changes rise in over 420 ms; the drawer carries a vermilion spine, the palette a marigold lead.

## UX flows
1. Home: one "Search themes" button that opens `/ask` (the only search box lives there), then the
   scroll story through the six speeches.
2. `/ask` with no query: masthead and an index of the 30 curated themes.
   `/ask?q=…&m=extractive`: skeleton, then the result header, speech strip and timeline; filters, Why?
   disclosures, amounts ledger, receipt, Markdown export, print.
3. Citation drawer: Esc closes, focus is trapped and restored, previous/next paragraph, copy citation.
4. Command palette: Ctrl or ⌘ K (no header button; the header carries only Atlas and How accurate). Slash focuses search.
5. Failure states: server down, cold start (after 6 s), 429 with Retry-After, 4xx, refused, not found.

## Accessibility
Skip link, landmark structure, visible focus ring, labelled controls, `aria-live` for loading and results,
focus moved to the result heading, 44 px targets for primary controls, contrast checked for text on paper.
