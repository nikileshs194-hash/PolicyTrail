# PolicyTrail design system

Mode: Persuade on the home page, Operate on `/ask`, `/atlas` and `/accuracy`.

## Who it is for
A student, journalist or researcher on a deadline who needs what each Union Budget speech said about a
theme, with a paragraph they can quote and check. They do not want a chatbot; they want a trail they can
verify in under a minute.

## Visual world: the ledger room
Warm ivory paper, ink, oxblood and aged gold, like a bound record. Light only. The hero is a giant serif
wordmark overlapped by a 3D scene: six paper sheets (the six speeches) on a rising spiral, threaded by a
gold line with a travelling bead. The same thread becomes the vertical timeline on the results page.

| token | value | use |
|---|---|---|
| paper | `#f4eee3` | page |
| card | `#fbf8f2` | cards, drawer |
| ink | `#1a1612` | text |
| oxblood | `#8a2818` | alerts, links in focus |
| gold / gold-text | `#b08a4a` / `#7d5f2a` | thread, citation chips (text uses the darker gold for contrast) |
| sage | `#2c5a45` | "mentioned" |
| stone | warm grey | "no mention" |

Type: Instrument Serif (display), Newsreader (reading text, quotes), Schibsted Grotesk (UI). All
self-hosted through `@fontsource`; no external font requests.

## Rules
- Status is never colour alone: text plus an icon. "No mention" cards carry a hatch pattern and a dashed bead.
- Every claim has a citation chip that opens the full paragraph, the quote highlighted, and the PDF page.
- No decorative gradients, no dark mode, no emoji, no fake numbers. Every figure comes from the API.
- Motion: expo-out, 150 to 900 ms, transform and opacity only. Reduced motion removes the scene, the smooth
  scroll and the reveal animations; the page still reads in full.
- 3D is progressive: no WebGL or reduced motion shows a CSS stack of six sheets instead.

## UX flows
1. Home: search (combobox of 30 themes), examples, scroll story through the six speeches.
2. `/ask?q=…&m=extractive`: skeleton, then the timeline; filters, Why? disclosures, receipt, Markdown export, print.
3. Citation drawer: Esc closes, focus is trapped and restored, previous/next paragraph, copy citation.
4. Command palette: Ctrl or ⌘ K. Slash focuses search.
5. Failure states: server down, cold start (after 6 s), 429 with Retry-After, 4xx, refused, not found.

## Accessibility
Skip link, landmark structure, visible focus ring, labelled controls, `aria-live` for loading and results,
focus moved to the result heading, 44 px targets for primary controls, contrast checked for text on paper.
