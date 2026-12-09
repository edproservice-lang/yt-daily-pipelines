# yt-daily-pipelines

Free daily YouTube pipelines that run on GitHub Actions (no paid services):

| Workflow | Channel | Schedule (America/Sao_Paulo) |
| --- | --- | --- |
| `Desfecho daily` (`desfecho.yml`) | O Desfecho Inesperado (pt-BR) | build 09:30; long 13:00, Shorts 16:30, 20:00, 23:30, 07:30, 11:00 |
| `Curious Canine daily` (`curiouscanine.yml`) | Curious Canine Facts (en) | build 11:00; long 14:30, Shorts 17:30, 21:00, 00:30, 10:00, 13:15 |
| `Curious Canine pinned comment` | Curious Canine Facts | 14:50 and 15:30 (posts the pinned comment once the long video is public) |

Scheduled runs only start when the repository variable `PIPELINE_ENABLED` is `true`. Manual runs (`workflow_dispatch`) default to `dry_run=true`: everything is built and attached as an artifact, nothing is uploaded and no state is committed.

- Text: Gemini → Groq → GitHub Models → OpenRouter (`common/ai.py`), with auto-fix of section lengths.
- Images: Curious Canine uses stock photos checked by Gemini vision (`common/vision_check.py`); Desfecho uses RealVisXL Lightning on CPU.
- Music: licensed tracks are stored encrypted in `music-enc/` (key in the `MUSIC_KEY` secret); rotation logs in `music-library/*/used.log` are committed after each real run. Add new tracks with `MUSIC_KEY=... python common/music_crypt.py encrypt SRC_DIR music-enc/<channel>`.
- Upload: YouTube Data API (`desfecho/pipeline/yt_upload.py`), private + `publishAt` staggered schedule.
- Failures open a GitHub issue labelled `pipeline-failure`.

Secrets: `YT_TOKEN_CURIOUSCANINE`, `YT_TOKEN_DESFECHO`, `GEMINI_API_KEY_TVRECEITAS`, `GROQ_API_KEY`, `PIXABAY_API_KEY`, `UNSPLASH_KEY_FILE`, `MUSIC_KEY`, optional `OPENROUTER_API_KEY`.
