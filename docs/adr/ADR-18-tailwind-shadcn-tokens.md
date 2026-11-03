# ADR-18 Tailwind v4 and shadcn/ui design tokens (no React)

Status: accepted (draft by agent; pending human review) · Date: 2026-11-02 · Requested by the user: "Set up Tailwind and shadcn/ui, redesign with consistent spacing, one accent colour, dark mode, subtle animation. Only change presentation; do not modify data fetching, Supabase calls, auth or env handling."

## Context
The pages are plain HTML and one `app.js`, served by the FastAPI app, with no build step and no React. shadcn/ui is a React component library. `docs/DECISIONS.md` (rows 12 and the UI note) said the Core UI is minimal and "a polished front end is out of Core"; the user has now asked for one. `docs/DESIGN.md` sections 6 and 7 are binding on the result: neutral palette, one accent, red reserved for emergencies, tokens defined once, light and dark themes, contrast >= 4.5:1, large tap targets, works on low-end Android and spotty networks.

## Decision
- **Tailwind v4 via its CLI, in its own package `ui/`** (exact pins `tailwindcss` and `@tailwindcss/cli` 4.3.3). `ui/src/styles.css` compiles to `web/style.css`, which is committed, so the Vercel Python deploy needs no Node and does not see a `package.json`. `npm run check` rebuilds and fails if the committed CSS is stale.
- **shadcn/ui as the design system, not as React components.** We use its token names (`--background`, `--card`, `--primary`, `--muted`, `--border`, `--ring`, `--radius`, destructive), its radius and spacing feel, and its Button (default and outline), Card, Input, Badge and Alert recipes. The pages keep their existing class names (`.card`, `.notice`, `.chips`, `button.secondary` ...) and those are styled with `@apply`, so **no JavaScript changed**: `app.js` is byte-identical.
- **One accent:** teal (`--primary`). Neutrals for everything else. Red only for emergencies and errors. The old amber banner and notices are now neutral; DESIGN.md's "amber = human-wait" role is not used by any current screen.
- **Dark mode:** a `.dark` class on `<html>`, set by a small `web/theme.js` before first paint (system setting until the person picks; the pick is remembered in `localStorage`, held in memory when storage is blocked). A toggle button is added to the header by that script.
- **Motion:** a 200 ms rise on cards and messages, a 250 ms page fade, hover and press feedback on buttons and link cards, a pulse on "Looking in your records...". None on the front desk queue (it re-renders every 10 s and would flicker). All animation and transition is off under `prefers-reduced-motion`.
- **No external fonts or scripts.** System font stack with Devanagari fallbacks (DESIGN.md: strings must survive Hindi and Marathi). The stylesheet is about 27 KB, 5 KB gzipped.

## Not done, on purpose
- shadcn's CLI and React components (needs a React build and a rewrite of every page's rendering and fetch code; that would change data fetching and auth code, which the request forbids).
- Utility classes inside `app.js` strings (would edit JS) and Tailwind scanning of `app.js` (the word list in JS strings would emit stray utilities).

## Switch trigger
If the front end moves to React or Next.js (for example a polished Pro-tier app), adopt shadcn/ui proper: the variable names in `ui/src/styles.css` already match its theme, so components can be added without redoing the palette.

## Verified
Contrast computed from the token values, light and dark (all text pairings >= 5.0:1, focus ring >= 6:1, control borders >= 3:1); screenshots of every screen in both themes at 1100 px and 390 px reviewed; no sideways scroll at 320 px; browser tests for dark mode, toggle persistence, blocked storage, reduced motion; all earlier browser tests unchanged and passing.

## Known issue left alone (outside "presentation only")
After login the account box shows the text "null" beside Log out: `signedIn()` in `app.js` passes a `null` role notice to `append()`. A one-line JavaScript fix; not made because the request forbids touching auth code.

## Addendum: the Sahyog logo in the header (2026-11-02)
The client's logo (`Sahyog Healthcare Logo.png`, a single-colour mark on a white background, 2078x757, 1 MB) is shown in every page header, next to the text "Care Companion" (hidden below 23 rem so the logo fits the narrowest phones).
- **`web/logo.png` is generated, not copied:** `ui/tools/make_logo.py` crops the empty margin, scales to 3x the 36 px display height, and turns the white background into transparency while keeping the exact brand colour (#047e84), so it works on the light and dark themes without a white box. 511x108, 29 KB (was 1 MB). Regenerate with `uv run --with pillow python ui/tools/make_logo.py <original>`; Pillow is only needed for that, not by the site. A test fails if the file is large or opaque.
- **Dark mode:** the logo is lifted 25% in brightness (`filter`) because the brand teal is dim on near-black; the hue is unchanged.
- **Header width:** the header container is now 64 rem (the reading column stays 40 rem) so the logo and the five nav items share one row on a desktop.
- **Brand vs accent:** the logo teal (#047e84) is lighter than the site accent (#00696a). White text on the logo teal is 4.86:1 (passes, narrowly), so the accent was left as is; aligning the two is a token change in `ui/src/styles.css` if wanted.

## Addendum: lobby photo behind the home page cards (2026-11-03)
The home page heading and the two cards now sit on a full-width band with the user-supplied photo `Dreamy Teal Healthcare Lobby.png` (already blurred: a cream and teal hospital lobby).
- **Assets:** `web/lobby.webp` (1600 px, 26 KB) and `web/lobby-sm.webp` (800 px, 11 KB, used under 40 rem), generated by `ui/tools/make_lobby.py` from the 1.5 MB PNG. Tests fail if they grow past 60 KB and 30 KB or stop being WebP.
- **One photo, two themes:** in dark mode the photo is darkened with a CSS filter (brightness 0.5) instead of needing a second image. The band is a `main.hero`; the pages' other `main` elements are unchanged.
- **Legibility is measured, not judged by eye:** a wash of the page colour sits on the photo (strong behind the heading, light in the middle, a full fade into the page at the bottom), the cards are 85% opaque with a blur, and a browser test hides the text, samples the real pixels behind every text element and requires 4.5:1 in light and dark at desktop and phone widths. The first version failed it: the grey subtitle measured 3.2:1 over the photo, so inside the band it uses the full text colour. Worst case now: card titles 5.7:1.
- **Licence:** the image came from the user (generated from a prompt written for this site). Whether its terms allow use on a client's site is for the owner to confirm.
