import os
import pathlib
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

def main():
    token_path = os.path.expanduser("~/.secrets/desfecho-youtube-token.json")
    if not os.path.exists(token_path):
        print("Token not found:", token_path)
        return
    creds = Credentials.from_authorized_user_file(token_path)
    youtube = build("youtube", "v3", credentials=creds)

    res = youtube.channels().list(mine=True, part="contentDetails").execute()
    uploads_id = res["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

    titles = []
    req = youtube.playlistItems().list(playlistId=uploads_id, part="snippet", maxResults=50)
    while req:
        resp = req.execute()
        for item in resp["items"]:
            titles.append(item["snippet"]["title"])
        req = youtube.playlistItems().list_next(req, resp)

    print("Fetched titles:", titles)
    p = pathlib.Path("state/desfecho/titles.txt")
    existing = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    all_titles = list(dict.fromkeys(existing + titles))
    p.write_text("\n".join(all_titles) + ("\n" if all_titles else ""), encoding="utf-8")
    print("Updated titles.txt with", len(all_titles), "titles")

if __name__ == "__main__":
    main()
