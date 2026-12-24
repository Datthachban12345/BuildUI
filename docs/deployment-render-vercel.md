# Deploy BuildUI to Render and Vercel

The backend is a FastAPI service with an Astryx CLI dependency. Deploy it as a
Docker web service on Render. Deploy only `frontend/` as a Vite project on
Vercel; Vercel must call the Render API and must not receive provider secrets.

## 1. Render backend

1. Push the repository to GitHub, then create a Render Blueprint from it.
   `render.yaml` configures the Docker service, health check, OpenRouter model,
   and automatic deploys on later pushes (`autoDeployTrigger: commit`).
2. When Render prompts for values, enter the OpenRouter API key and the exact
   frontend origin, for example `https://<your-project>.vercel.app`. Never put
   API keys in Git, Docker build arguments, or frontend `VITE_*` variables.
3. Render builds from the repository root using `Dockerfile`. The image pins
   Node.js and pnpm for the repository-pinned Astryx CLI, installs Python
   dependencies, and starts Uvicorn on Render's `PORT`.
4. Wait for `/api/health` to report healthy. Its `llm_configured` value should
   be `true`.

## 2. Vercel frontend

Create a Vercel project connected to the same GitHub repository:

- Root Directory: `frontend`
- Framework Preset: Vite
- Build Command: `pnpm build`
- Output Directory: `dist`
- Install Command: `pnpm install --frozen-lockfile`
- Environment Variable: `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`

Set the API URL for Production and Preview environments as needed. The value is
public; do not place provider API keys in Vercel frontend variables. Redeploy
after changing environment variables.

For local development, copy `frontend/.env.example` to `frontend/.env.local`.
The default remains `http://localhost:8000` when the variable is unset.

## 3. Connect, domain, and verify

1. Copy the exact Vercel deployment origin into Render's `CORS_ORIGINS`.
   Multiple origins may be comma-separated. Keep the scheme, omit trailing
   slashes, and include each Preview origin only if it should access the API.
2. Use the DNS records shown by Vercel for the frontend domain. If using an API
   subdomain, add it as a custom domain in Render and use Render's displayed DNS
   records. DNS values depend on the selected accounts and domains.
3. Vercel and Render provision HTTPS for configured custom domains. Confirm
   both dashboards show the domains as verified and TLS certificates active.
4. From the deployed frontend, submit a prompt and verify `/api/agent/chat`
   streams SSE events to completion. Also check browser network/console output
   and Render logs for CORS, provider, and Astryx errors.
5. GitHub-connected Vercel projects deploy frontend changes automatically;
   the Render Blueprint has `autoDeployTrigger: commit` for backend changes.

The repository configuration can be prepared here, but creating the cloud
services, entering secrets, purchasing a domain, and editing DNS require access
to the user's Render, Vercel, GitHub, and domain-provider accounts.
