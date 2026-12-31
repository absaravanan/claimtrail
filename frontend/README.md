# Claimtrail frontend

React, TypeScript, and Vite frontend for the patent research workbench.

Follow the [root README](../README.md#run-locally) for first-time setup and starting the complete app with `./scripts/dev.sh`.

Configuration lives in the repository-root `.env`, copied from [`.env.example`](../.env.example). Vite reads this directory for both its server settings and public `VITE_` variables. Do not create a separate `frontend/.env.local`. Never put credentials in `VITE_` variables: these are included in browser code. Restart Vite after configuration changes.

To run only the frontend after setup:

```sh
cd frontend
npm run dev -- --host 127.0.0.1 --port 3101
```

The API must be running separately on port 9096; `BACKEND_PROXY_TARGET` in the root `.env` controls the development proxy. Open [the workbench](http://localhost:3101/#/patents).

Create a production build with `npm run build`. The generated files are in `frontend/dist/`; the development API proxy is not part of that build.
