# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + TypeScript + Vite in `ui/`, Three.js through React Three Fiber, GSAP and Lenis for motion, built into `ui/dist` and served by the existing FastAPI app at `/`. (Chosen by the user's brief; the backend is unchanged.)

## Users

Students, journalists and researchers (confirmed). They arrive with a theme in mind ("Artificial Intelligence", "Agriculture") and need to know what each Union Budget speech said about it, in which paragraph, so they can quote it and check it against the original.

## Product Purpose

PolicyTrail gives a year-by-year, paragraph-cited timeline of a theme across six Union Budget speeches (2022-23, 2023-24, Interim 2024-25, 2024-25, 2025-26, 2026-27). Every speech is answered: the relevant paragraphs, or an explicit "No mention" with the closest paragraphs and scores. It reports only what the speeches say. It never judges whether a policy worked, never gives advice, and cites year and paragraph for every statement. Success: a first-time visitor gets a cited timeline in one search and can open any citation against the original paragraph and PDF page.

## Positioning

A reading instrument, not a chatbot: transparent about what it searched, what it did not find, and how it decided (answer receipt, confidence, audit notes). Free tools only.

## Voice and constraints

* Plain, exact, product-specific copy. No marketing superlatives, no invented statistics, testimonials or certifications.
* Fixed disclaimer visible on every result.
* "No mention" is a first-class result, never an error.
* Accessibility target WCAG 2.2 AA, keyboard-first search, reduced-motion support, status never conveyed by colour alone.
* Real data only: the UI calls the existing API (`/api/timeline`, `/api/paragraph`, `/api/atlas`, plus read-only `/api/themes`, `/api/speeches`, `/api/source`).

## Open decisions

* Brand name stays "PolicyTrail". No logo asset exists yet; a wordmark is used.
* Groq key not yet configured: the site works in quotes-only mode and says so.
