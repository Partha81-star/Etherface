# EtherFace · Identity Access

[![CI](https://github.com/Partha81-star/Etherface/actions/workflows/ci.yml/badge.svg)](https://github.com/Partha81-star/Etherface/actions/workflows/ci.yml)

EtherFace is a face-authentication platform with a **live head-turn liveness check**
and a **tamper-evident audit ledger anchored on an EVM blockchain**.

**Live demo:** https://etherface-eb4f3.containers.snapdeploy.app (free hosting: the
first visit after a quiet spell shows a wake-up page for about a minute).

- **Admin portal:** enroll members with one consented face sample, pause or restore
  access, re-capture or erase face templates, monitor every sign-in attempt, and
  anchor the audit ledger on-chain.
- **Member portal:** enter a member ID, complete a live face scan (a straight photo
  plus a random left/right head turn), and receive a short-lived session.
- **Self-service demo:** visitors create a temporary `DEMO-XXXXX` identity with their
  own face and try the full sign-in flow. Demo identities are erased after 24 hours.

> EtherFace is a portfolio prototype. The head-turn challenge stops printed photos,
> but it is not certified presentation-attack detection. Pair it with MFA before
> protecting anything sensitive.

## Features

| Area | What it does |
| --- | --- |
| Face engine | OpenCV **YuNet** detection + **SFace** 128-d embeddings (Apache-2.0, CPU-only, no dlib build). dlib and MediaPipe remain as optional backends. |
| Quality gate | Rejects faces that are too small, too dark, overexposed, blurry, side-on, or accompanied by other faces, with a specific fix for each. |
| Liveness | Server-issued random challenge ("turn your head to your left/right"), verified from facial-landmark yaw across frames. A flat photo cannot produce the nose-to-eye shift. Modes: `off`, `optional`, `required`. |
| One-to-one matching | Login compares the capture only with the claimed member's template. Failures never reveal whether an ID exists. |
| Audit ledger | Every enrollment, status change, re-enrollment, erasure and sign-in is a SHA-256 hash-chained record. Editing any row breaks every hash after it. Records hold member IDs and outcome codes only. |
| Blockchain anchoring | The ledger head hash is registered on the `ContentRegistry` Solidity contract. Verification recomputes the chain and checks each anchor on-chain. Works against Hardhat, a public testnet, or an embedded in-process EVM. |
| Privacy | Photos are processed in memory and discarded. Members can be erased completely (template, sessions). Demo data expires automatically. |
| Admin tools | Live stats, 7-day activity chart, attempts log with CSV export, member search and filters, re-enrollment flagging when the face model changes. |
| Always-on deployment | Single container serves API + UI, Postgres (Neon) for durable data, keep-alive pinging, and a frontend that rides out cold starts with a "waking up" banner and automatic retries. |

## Architecture

```
Browser ──► Docker container (SnapDeploy or Render): FastAPI API + built React UI
                    │            │
                    │            └── ContentRegistry contract
                    │                (embedded EVM / Hardhat / testnet)
                    └── PostgreSQL (Neon) or SQLite
```

The old Vercel address redirects to the live container (`frontend/vercel.json`).

| Path | Contents |
| --- | --- |
| `backend/app` | FastAPI app: auth, members, liveness, demo, ledger, chain, face engine |
| `frontend/src` | React + TypeScript + Tailwind single-page app |
| `chain` | Hardhat project with the `ContentRegistry` contract and tests |
| `Dockerfile` | Production image (frontend build + Python runtime + face models) |
| `render.yaml` | Render Blueprint for the free tier |
| `.github/workflows` | CI (tests, lint, build, Docker smoke test) and keep-alive pinger |

## Run locally (no Docker)

Prerequisites: Python 3.12 and Node.js 22 or newer.

```powershell
# Terminal 1: API on http://localhost:8000
cd backend
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv312\Scripts\python.exe scripts\download_models.py
$env:DEMO_MODE = "1"
.\.venv312\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Terminal 2: UI on http://localhost:5173 (proxies /api to the backend)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Default local admin: `admin@faceverify.local` / `admin123`.
The default password is shown only while no `ADMIN_PASSWORD` is configured.

Without a running Hardhat node the backend anchors to an embedded EVM automatically.
To use a real local chain, run `npm install && npm run node` in `chain/` first. The
backend deploys the contract to it on first use.

## Run with Docker

```powershell
docker compose up --build
```

Open http://localhost:8000. This starts the app container and a Hardhat node.

## Deployment (free)

The whole stack runs on free tiers. One Docker image serves both the UI and the
API, so any host that builds a Dockerfile from GitHub works.

| Piece | Service | Notes |
| --- | --- | --- |
| Database | **Neon** free Postgres (no card) | Hosts wipe free disks on restart; Neon keeps members and the ledger. |
| App, no card | **SnapDeploy** free container | 512 MB, sleeps after 15 idle minutes, wakes on the next page visit (about a minute). 100 awake hours/month. |
| App, with a card | **Render** free web service | 512 MB, 750 hours/month. New accounts may be asked for a card. |

### No-card setup (Neon + SnapDeploy)

1. **Neon:** sign in at [neon.tech](https://neon.tech) with GitHub, create a project
   (region: Singapore or nearest), click **Connect** and copy the connection string
   (`postgresql://…?sslmode=require`).
2. **SnapDeploy:** sign in at [snapdeploy.dev](https://snapdeploy.dev) with GitHub,
   click **+ Deploy → GitHub repository**, pick this repository and the `master`
   branch. On the environment-variables screen set `DATABASE_URL` to the Neon string
   and `ADMIN_PASSWORD` to a password of your choice, then **Deploy**. The root
   `Dockerfile` is used as-is and every push redeploys.
3. Do **not** add a keep-alive ping on SnapDeploy: it would use up the monthly hours.

### Render setup (needs a card on some accounts)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Partha81-star/Etherface)

Use the button (it reads `render.yaml`), paste the Neon string into `DATABASE_URL`
and choose an `ADMIN_PASSWORD`. To keep the instance warm, set the repository
variable `APP_URL` to your Render URL; the `keep-alive` workflow then pings
`/health` every 10 minutes.

### Permanent on-chain anchors (optional)

The embedded EVM resets when the server restarts, and the UI says so. For permanent
anchors, deploy the contract to a public testnet and configure:

```dotenv
CHAIN_MODE=rpc
RPC_URL=https://rpc-amoy.polygon.technology
PRIVATE_KEY=<funded testnet key>
CONTRACT_ADDRESS=<address from `npm run deploy:amoy` in chain/>
```

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+aiosqlite:///./face_verify.db` | SQLite or Postgres (`postgres://` and `postgresql://` are accepted) |
| `ADMIN_EMAIL` / `ADMIN_NAME` | `admin@faceverify.local` | Admin identity |
| `ADMIN_PASSWORD` or `ADMIN_PASSWORD_HASH` | local default `admin123` | Admin credential (hash with `python -m app.auth_service`) |
| `FACE_BACKEND` | `auto` | `opencv_sface`, `face_recognition`, `mediapipe` |
| `OPENCV_MATCH_SIMILARITY` | `0.40` | Minimum cosine similarity for an SFace match |
| `LIVENESS_MODE` | `optional` | `off`, `optional`, `required` |
| `DEMO_MODE` | `0` | Enable self-service demo identities |
| `DEMO_MEMBER_TTL_HOURS` | `24` | Lifetime of demo identities |
| `CHAIN_MODE` | `auto` | `auto`, `rpc`, `embedded`, `off` |
| `RPC_URL` / `PRIVATE_KEY` / `CONTRACT_ADDRESS` | — | External chain settings |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Extra CORS origins (comma-separated) |

## API overview

Interactive docs: `/docs`. Main endpoints:

- `GET /health` (liveness probe), `GET /api/system/status` (database, face model, chain)
- `POST /api/admin/login`, `GET /api/admin/overview`, `GET /api/admin/authentication-attempts`
- `POST|GET /api/admin/members`, `PATCH …/{id}/status`, `POST …/{id}/face`, `DELETE …/{id}`
- `POST /api/auth/challenge`, `POST /api/auth/face`, `GET /api/auth/me`, `GET /api/auth/me/activity`
- `POST /api/demo/enroll`
- `GET /api/admin/ledger`, `POST /api/admin/ledger/anchor`, `POST /api/admin/ledger/verify`

## Tests

```powershell
cd backend;  .\.venv312\Scripts\python.exe -m pytest -q
cd chain;    npm test
cd frontend; npm run lint; npm run build
```

CI runs all three plus a Docker build that boots the image and smoke-tests the API and UI.

## Privacy and security boundaries

- Only members enrolled by an administrator (or a consenting demo visitor) are matched.
- Login is member ID plus face: one-to-one verification, never a directory-wide search.
- Images are never written to disk. Templates, tokens and raw distances never leave member APIs.
- Sessions are random opaque tokens stored as SHA-256 digests. Admin passwords use PBKDF2-HMAC-SHA256.
- The audit ledger and on-chain anchors contain no names, emails, images or templates.
- Rate limits apply per member ID and per client IP. Deactivation revokes sessions immediately.
