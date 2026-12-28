# NovaVideo AI — Frontend

Standalone React + Vite + TypeScript + Tailwind CSS v4 SPA (deployed independently on Vercel Hobby).

## Prerequisites

- Node.js `>=20.19.0` (or `>=22.12.0`)
- npm

## Local Setup

```powershell
Copy-Item .env.example .env
npm install
npm run dev
```

App runs on `http://localhost:5173`. Ensure the separate FastAPI backend is running on `http://127.0.0.1:8000` (or update `VITE_API_BASE_URL` in `.env`).

## Typecheck & Production Build

```powershell
npm run build
```
