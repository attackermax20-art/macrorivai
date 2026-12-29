# Deploying the Macroribai License Server (Cloudflare Workers + D1)

## Quick 1-Script Deploy (Windows PowerShell)
Run from the repo root:
```powershell
powershell -ExecutionPolicy Bypass -File "server\cloudflare-worker\deploy.ps1"
```
This logs you in to Cloudflare, creates `macroribai-licenses`, updates `wrangler.toml`, runs `schema.sql`, uploads `ED25519_PRIVATE_KEY`, asks for your `ADMIN_SECRET`, deploys the Worker, and writes `LICENSE_SERVER_URL` into `macroribai/licensing.py`.

## Manual Steps (if preferred)
1. **Generate your Ed25519 keypair** (on your PC inside the repo):
   ```powershell
   python tools/license_keys.py
   ```
   - Put the printed **Public Key** into `macroribai/licensing.py` (`PUBLIC_KEY_B64`).
   - Keep the **Private Key** secret (only uploaded to Cloudflare in step 4).

2. **Create & initialize the free Cloudflare D1 database**:
   ```powershell
   cd server/cloudflare-worker
   npx wrangler login
   npx wrangler d1 create macroribai-licenses
   ```
   Copy the `database_id` printed by Wrangler into `server/cloudflare-worker/wrangler.toml`, then run:
   ```powershell
   npx wrangler d1 execute macroribai-licenses --remote --file=schema.sql
   ```

3. **Set Worker secrets** (never stored in Git):
   ```powershell
   npx wrangler secret put ADMIN_SECRET
   npx wrangler secret put ED25519_PRIVATE_KEY
   ```

4. **Deploy Worker**:
   ```powershell
   npx wrangler deploy
   ```
   Copy your deployed `https://macroribai-license.<subdomain>.workers.dev` URL into `macroribai/licensing.py` (`LICENSE_SERVER_URL`).

5. **Manage Codes**:
   - Web dashboard: open `https://macroribai-license.<subdomain>.workers.dev/admin`
   - Or CLI: `python tools/license_admin.py create --plan weekly --count 5 --note "Beta Batch 1"`

## Update an existing Worker with Bug Reports

From `server/cloudflare-worker`, use the project's existing Cloudflare account and database:

```powershell
npx wrangler d1 execute macroribai-licenses --remote --file=schema.sql
npx wrangler deploy
```

Apply the schema first so the Bug Reports tab can read its table as soon as the new Worker is live. Existing licenses, secrets, and bindings stay in place. Verify with `node --test test/bug-reports.test.mjs` on Node 24 and then a consented test report from the updated desktop app. The dashboard shows up to 100 recent reports and the scheduled job removes reports after 30 days.
