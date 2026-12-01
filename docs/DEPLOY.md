# Deploying the hosted demo

Target: **Neon** (PostgreSQL) + **Render** (API container) + **Vercel** (web). The container also serves
the web app, so Render alone is enough to try it; Vercel adds a separate static front end.

## 1. Database (Neon)
1. Create a project and database. Copy the connection string and change the scheme to
   `postgresql+psycopg://` (keep `?sslmode=require`).

## 2. API (Render)
1. Push this repository to GitHub.
2. In Render choose **New → Blueprint**, select the repository (it reads `render.yaml`).
3. Paste the Neon string for `SCK_DATABASE_URL`. Leave `SCK_CORS_ORIGINS` as `[]` if you only use the
   Render URL, or set it to the Vercel origin as a JSON list.
4. Deploy. On first start the container runs migrations and seeds the synthetic demo organisations
   (about a minute). Open `https://<service>.onrender.com` and sign in with any demo account
   (password `demo1234`).

`SCK_DEMO_LOGIN=true` and `SCK_SEED_DEMO_DATA=true` are for the hosted demo only. Remove both for real tenants.
Uploaded files live on the attached disk (`/data/storage`).

## 3. Web (Vercel, optional)
1. Import the repository, set **Root Directory** to `web`.
2. In `web/vercel.json` replace `YOUR-API-HOST` with the Render hostname and commit.
3. Deploy. Add the Vercel origin to `SCK_CORS_ORIGINS` on Render if the browser calls the API directly.

## 4. Host demos (optional)
Run `hosts/` as a second Render web service (Python): start command
`uvicorn app:app --host 0.0.0.0 --port $PORT`, with `SWIFT_API_URL` set to the API origin and
`SCK_SEED_HOST_SECRET` set to the same value as the API service.

## Check it works
`GET /api/health` returns `ok`; sign in as `admin`; open Clients, then Knowledge; sign in as a worker
(`arjun.rider`) and ask for Parcel pickup.
