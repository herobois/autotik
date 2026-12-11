# TikTok Automation System

Complete TikTok video automation: Download (no watermark) → Upload to Cloudflare R2 → Repost to your TikTok → Delete from R2

## Features

- 🎬 Download TikTok videos without watermark
- ☁️ Upload to Cloudflare R2 storage
- 🔄 Repost to your TikTok with original caption
- 🗑️ Auto-delete from R2 after upload
- 🤖 Profile automation (batch process multiple videos)
- 🌐 REST API for remote access

## Architecture

- **Backend**: FastAPI + Playwright (Python)
- **Storage**: Cloudflare R2 (S3-compatible)
- **Frontend**: Next.js admin dashboard (optional)
- **Deployment**: Render.com

## Local Setup

### 1. Install Dependencies

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure Environment

Create `.env` file:

```bash
CLOUDFLARE_ACCOUNT_ID=your_account_id
CLOUDFLARE_R2_ACCESS_KEY_ID=your_access_key
CLOUDFLARE_R2_SECRET_ACCESS_KEY=your_secret_key
CLOUDFLARE_R2_BUCKET_NAME=tiktok-videos
```

### 3. Add TikTok Cookies

Export your TikTok cookies to `cookies.json` (use browser extension like "Cookie Editor")

### 4. Run Locally

**Single video:**
```bash
.venv/bin/python tiktok_downloader.py "https://www.tiktok.com/@user/video/123"
```

**Profile automation:**
```bash
.venv/bin/python tiktok_profile_automation.py @username 10
```

**API Server:**
```bash
python api_server.py
# API available at http://localhost:8000
```

## 🔐 Security

The API uses API Key authentication. All requests (except `/health`) require an `X-API-Key` header.

**Generate a secure API key:**
```bash
openssl rand -hex 32
```

**Set in environment:**
```bash
# Python API (Render)
API_KEY=your-secure-random-key-here

# Next.js Dashboard (Render)
NEXT_PUBLIC_API_KEY=your-secure-random-key-here
```

**Usage:**
```bash
curl -X POST https://autotik-2.onrender.com/download \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-secure-random-key-here" \
  -d '{"video_url": "https://www.tiktok.com/@user/video/123"}'
```

## Deploy to Render

### 1. Push to GitHub

```bash
git init
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/YOUR_USERNAME/tiktok-automation.git
git push -u origin main
```

### 2. Create Render Service

1. Go to https://render.com
2. Click **New +** → **Web Service**
3. Connect your GitHub repo
4. Render will auto-detect `render.yaml`
5. Add environment variables:
   - `CLOUDFLARE_ACCOUNT_ID`
   - `CLOUDFLARE_R2_ACCESS_KEY_ID`
   - `CLOUDFLARE_R2_SECRET_ACCESS_KEY`
6. Click **Create Web Service**

### 3. Add Cookies as Secret File

1. In Render dashboard → Your service → **Environment**
2. Click **Secret Files**
3. Add `cookies.json` with your TikTok cookies

### 4. Deploy

Render will automatically build and deploy. Your API will be available at:
```
https://your-service.onrender.com
```

## API Endpoints

### Download Single Video

```bash
POST /download
Content-Type: application/json

{
  "video_url": "https://www.tiktok.com/@user/video/123"
}
```

**Response:**
```json
{
  "success": true,
  "video_id": "123",
  "author": "username",
  "caption": "Original caption",
  "r2_key": "videos/123.mp4"
}
```

### Automate Profile

```bash
POST /profile/automate
Content-Type: application/json

{
  "profile_url": "https://www.tiktok.com/@username",
  "max_videos": 10
}
```

**Response:**
```json
{
  "job_id": "uuid-here",
  "status": "pending"
}
```

### Check Job Status

```bash
GET /jobs/{job_id}
```

**Response:**
```json
{
  "status": "processing",
  "message": "Processing video 3/10",
  "progress": {
    "current": 3,
    "total": 10
  }
}
```

## Next.js Dashboard

Deploy the admin dashboard to Vercel:

```bash
cd tiktok-admin
npm install
npm run build
vercel deploy
```

Update the API endpoint in `tiktok-admin/app/page.tsx` to your Render URL.

## Cost

- **Render**: Free tier (750 hours/month)
- **Cloudflare R2**: Free tier (10GB storage, 1M Class A ops/month)
- **Total**: $0/month for small usage

## Notes

- Videos are only stored in R2 temporarily (during upload process)
- TikTok cookies expire after ~30 days - update `cookies.json` as needed
- Render free tier spins down after 15min inactivity (first request will be slow)
- Use Render paid plan ($7/month) for always-on service

## Troubleshooting

**Cookies expired:**
```bash
# Re-export cookies from browser
# Update cookies.json locally
# Re-deploy or update secret file on Render
```

**Playwright fails:**
```bash
# Locally:
playwright install chromium
playwright install-deps

# On Render: already handled in render.yaml
```

**R2 upload fails:**
```bash
# Check environment variables are set correctly
# Verify R2 token has Object Read & Write permissions
```

## License

MIT
