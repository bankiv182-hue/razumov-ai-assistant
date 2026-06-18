"""Helper to refresh a Google OAuth access token using a stored refresh_token.

Credentials JSON shape (stored encrypted in IntegrationAccount.credentials_enc):
{
  "client_id": "...",
  "client_secret": "...",
  "refresh_token": "...",
  "access_token": "...",      # cached
  "expires_at": 1234567890    # epoch seconds
}
"""
import time
import httpx
from typing import Dict


GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


async def get_access_token(creds: Dict) -> str:
    now = int(time.time())
    if creds.get("access_token") and creds.get("expires_at", 0) - 60 > now:
        return creds["access_token"]
    async with httpx.AsyncClient(timeout=20) as cli:
        r = await cli.post(GOOGLE_TOKEN_URL, data={
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "refresh_token": creds["refresh_token"],
            "grant_type": "refresh_token",
        })
        r.raise_for_status()
        data = r.json()
    creds["access_token"] = data["access_token"]
    creds["expires_at"] = now + int(data.get("expires_in", 3600))
    return creds["access_token"]
