# Frontend

React + TypeScript + Vite. The dev server proxies `/api/*` to the backend on
`localhost:8000` (see `vite.config.ts`), so run the backend first.

```bash
npm install
npm run dev      # http://localhost:5173 (use exactly this address for Google sign-in)
npm run lint
npm run build    # type-checks and builds to dist/
```

## Pages and components (`src/`)

- `App.tsx`: the sign-in screen, the app header (Dashboard / Ask / Import tabs, season
  picker, sign out), and keeping the season and tab in the address bar.
- `Dashboard.tsx`: the headline numbers (enrolled, change vs last year, returning,
  retention) and the Divisions and Returning players panels. Each part loads on its own
  and shows its own error with a Try again button.
- `Comparison.tsx`: the biggest gains and drops, and the division table with last
  year's column and Boys/Girls totals.
- `Returning.tsx`: returning vs new and re-registered / aged out / did not re-register.
- `PlayerNames.tsx`: "Show names" toggles. Names are fetched only when opened.
- `Ask.tsx`: the Ask tab. Suggested questions naming real seasons, each answer's facts
  (with their source and "data as of" date), possible explanations, limitations, and
  recommended actions, and how many questions are left today. Conversations aren't
  saved; the tab stays mounted while hidden so switching tabs keeps one.
- `Upload.tsx`: the import form (Spring/Fall + year), the update-vs-create preview, and
  the "Import complete" panel.
- `Icons.tsx`: small SVG icons. `format.ts`: number formatting.
- `index.css`: colors, type, and spacing (light and dark). `App.css`: layout and components.

Light and dark mode follow the operating system setting.
