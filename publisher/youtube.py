"""Stage 7 — publish a short to YouTube (DEFERRED / optional for POC).

Uploads a composed short via the YouTube Data API v3 with a resumable upload.
Not run in the POC — it needs an OAuth client secret + one-time user consent.

Setup (when you're ready):
  1. Create an OAuth 2.0 Desktop client in Google Cloud Console; enable the
     "YouTube Data API v3". Download client_secret.json into publisher/.
  2. pip install google-api-python-client google-auth-oauthlib google-auth-httplib2
  3. python publisher/youtube.py --short personas/cynic/clips/<id>_<slug>/short.mp4 \
         --meta  personas/cynic/clips/<id>_<slug>/meta.json --privacy private

The first run opens a browser for consent and caches a token in publisher/token.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CLIENT_SECRET = HERE / "client_secret.json"
TOKEN = HERE / "token.json"


def _get_service():
    # Imported lazily so the rest of the pipeline has no hard dependency on these.
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CLIENT_SECRET.exists():
                raise FileNotFoundError(
                    f"Missing {CLIENT_SECRET}. Create an OAuth desktop client and "
                    "download it there (see module docstring)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def upload_short(short_path: str | Path, meta: dict, privacy: str = "private") -> str:
    from googleapiclient.http import MediaFileUpload

    youtube = _get_service()
    title = meta.get("title", "Movie Short")
    body = {
        "snippet": {
            "title": title[:100],
            "description": meta.get("caption", ""),
            "tags": ["shorts", meta.get("persona", "")],
            "categoryId": "24",  # Entertainment
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(short_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  upload {int(status.progress() * 100)}%")
    video_id = response["id"]
    print(f"  published: https://youtu.be/{video_id}")
    return video_id


def main() -> None:
    ap = argparse.ArgumentParser(description="Upload a composed short to YouTube.")
    ap.add_argument("--short", required=True)
    ap.add_argument("--meta", required=True)
    ap.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    args = ap.parse_args()
    meta = json.loads(Path(args.meta).read_text())
    upload_short(args.short, meta, args.privacy)


if __name__ == "__main__":
    main()
