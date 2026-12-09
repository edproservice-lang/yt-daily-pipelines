#!/usr/bin/env python3
import os
import sys
import json
import argparse
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

def log(msg):
    print(f"[post_comment] {msg}")

def main():
    parser = argparse.ArgumentParser(description="Post pinned comment to YouTube video if public")
    parser.add_argument("state_dir", help="State directory containing uploads.json and meta.json")
    parser.add_argument("--channel", default="curiouscanine", help="Channel name")
    args = parser.parse_args()

    state_dir = Path(args.state_dir)
    uploads_path = state_dir / "uploads.json"
    meta_path = state_dir / "meta.json"

    if not uploads_path.exists() or not meta_path.exists():
        log("uploads.json or meta.json not found. Nothing to do.")
        sys.exit(0)

    try:
        uploads = json.loads(uploads_path.read_text())
        meta = json.loads(meta_path.read_text())
    except Exception as e:
        log(f"Error reading JSON files: {e}")
        sys.exit(1)

    full_upload = uploads.get("full", {})
    video_id = full_upload.get("id")
    has_comment = "comment" in full_upload
    pinned_comment = meta.get("pinned_comment")

    if not video_id:
        log("No full video ID found in uploads.json. Nothing to do.")
        sys.exit(0)

    if has_comment:
        log("Comment already posted for this video. Nothing to do.")
        sys.exit(0)

    if not pinned_comment:
        log("No pinned_comment found in meta.json. Nothing to do.")
        sys.exit(0)

    token_path = os.path.expanduser("~/.secrets/curiouscanine-youtube-token.json")
    if not os.path.exists(token_path):
        log(f"YouTube token file not found at {token_path}. Cannot post comment.")
        sys.exit(0)

    try:
        creds = Credentials.from_authorized_user_file(token_path)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())

        youtube = build("youtube", "v3", credentials=creds)

        # Check video privacy status
        resp = youtube.videos().list(part="status", id=video_id).execute()
        items = resp.get("items", [])
        if not items:
            log(f"Video {video_id} not found on YouTube.")
            sys.exit(0)

        privacy_status = items[0].get("status", {}).get("privacyStatus")
        log(f"Video {video_id} privacy status: {privacy_status}")

        if privacy_status != "public":
            log("Video is not public yet. Exiting without posting comment.")
            sys.exit(0)

        # Insert commentThread
        body = {
            "snippet": {
                "videoId": video_id,
                "topLevelComment": {
                    "snippet": {
                        "textOriginal": pinned_comment
                    }
                }
            }
        }
        comment_resp = youtube.commentThreads().insert(part="snippet", body=body).execute()
        thread_id = comment_resp.get("id")

        if thread_id:
            full_upload["comment"] = {"id": thread_id}
            uploads["full"] = full_upload
            uploads_path.write_text(json.dumps(uploads, indent=2))
            log(f"Successfully posted pinned comment! Thread ID: {thread_id}")
        else:
            log("Failed to retrieve thread ID from comment insertion response.")

    except Exception as e:
        log(f"API error while checking video status or posting comment: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
