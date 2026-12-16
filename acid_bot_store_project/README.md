# ACID BOT STORE — deployable starter

This project contains the existing storefront and a FastAPI backend scaffold for Daraja STK Push, callback-based payment confirmation, one-account-per-order licence records, private EX5 release uploads, and authenticated downloads.

## Important status
- The storefront is real frontend code; this backend is an integration starter, not a live deployed service.
- No payment can be accepted until genuine Safaricom Daraja credentials, a public HTTPS callback URL, shortcode/passkey, and product prices are configured.
- The four compiled EX5 binaries are not included. Upload each compiled file through the admin release endpoint after deployment.
- The EA source codes must be updated to call `/api/license/verify` before the licence can actually be enforced inside each EA. The API endpoint alone does not enforce licensing in an EA that never calls it.
- SQLite/private local disk are suitable for a small single-instance prototype only. For production, move orders to managed PostgreSQL and EX5 files to private object storage with short-lived signed URLs; configure backups and persistent storage.
- Use production Daraja only after sandbox testing. Do not publish claims of profitability or testing results without evidence.

## Run locally (Windows PowerShell)
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with real values only in your local environment.
uvicorn main:app --reload --port 8000
```
Open `http://127.0.0.1:8000`. Health check: `/api/health`.

## Upload a compiled product release
Set `ADMIN_TOKEN` in the server environment, then call:
```powershell
curl.exe -X POST "https://YOUR-API-DOMAIN/admin/releases/ACID%20FX%20PRO%20MTF" -H "Authorization: Bearer YOUR_ADMIN_TOKEN" -F "version=1.0.0" -F "file=@C:\path\ACID_FX_PRO_MTF.ex5"
```
Repeat for TITAN FX, NT 47 SNIPER and SCALPER254 using their exact product names and filenames.

## Required before going live
1. Configure prices (in KSh) for all four products.
2. Create a Safaricom Daraja app and configure consumer key/secret, shortcode, passkey and HTTPS callback URL.
3. Test STK Push and callback handling in sandbox; then obtain production access.
4. Use a persistent database and private object storage for production.
5. Integrate licence verification calls into each MQL5 EA and recompile all four EX5 files.
6. Deploy behind HTTPS and restrict admin access. Keep all secrets server-side.

## API endpoints
- `GET /api/health`
- `GET /api/catalogue`
- `POST /api/orders` — initiates an STK push after server-side configuration checks.
- `POST /api/mpesa/callback` — records provider callback result; never trust a screenshot or user-entered receipt as payment proof.
- `GET /api/orders/{order_id}`
- `POST /api/license/verify`
- `POST /admin/releases/{product}` — admin-only EX5 upload.
- `GET /api/download/{order_id}?license_id=...&mt5_account=...` — paid order and matching account required.

This starter needs a security review and live sandbox tests before real customer payments.
