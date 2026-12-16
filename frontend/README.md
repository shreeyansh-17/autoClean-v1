# AutoClean Frontend

React + Vite frontend for the AutoClean project.

## Getting Started

```bash
cd frontend
npm install
npm run dev
```

## Available Scripts

| Script | Description |
|--------|-------------|
| `npm run dev` | Start the Vite dev server on http://localhost:5173 |
| `npm run build` | Build for production into `dist/` |
| `npm run preview` | Preview the production build locally |
| `npm run lint` | Run ESLint |

## Folder Structure

```
src/
├── assets/        # Static assets (images, icons, fonts)
├── components/    # Reusable UI components
├── context/       # React context providers (Theme, Cleaning workflow state)
├── hooks/         # Custom React hooks
├── layouts/       # Page layout wrappers (MainLayout)
├── pages/         # Dashboard, New Cleaning, Profiling, Recommendations, Results, History, Reports, Settings
├── services/      # PyWebView Python↔JS bridge wrappers (pywebview.js)
└── styles/        # Global CSS & theme accent variables
```

## Desktop Backend Bridge

The frontend communicates directly with the Python backend (`desktop/api.py`) via `window.pywebview.api` wrapped in `src/services/pywebview.js`. Launch via `python app.py` (production bundle from `dist/`) or `python app.py --dev` alongside `npm run dev`.

