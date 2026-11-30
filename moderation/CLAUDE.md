# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
npm run setup          # create .venv, install dependencies, download the model
npm run setup:queues   # create the SQS queues (again after every ElasticMQ restart)
npm start              # run worker
npm run dev            # run worker with auto-reload (watchfiles)
npm test               # pytest with moto and a stub detector
```

`package.json` only wraps Python commands so the root `npm run dev` can start this service like the others; dependencies are in `requirements*.txt`.

## Architecture

Headless Python SQS worker: no HTTP server, no database. Folder structure mirrors `transcode` (`server.py`, `src/config`, `src/sqs`, `src/services`, `src/utility`, `scripts`). The message contract, label policy, threshold tuning and production notes are in `README.md`.

**Flow**: `transcode` sends `{ job_id: videoId, bucket: 'media', keys }` after uploading a video's frames; `upload` consumes `moderation-results` and saves `videos.moderation_status`. A job with neither `keys` nor `prefix` is an error, and a frame that can't be decoded makes the job an error unless another frame already failed it. A repeated `job_id` is skipped while the process remembers it (no result is resent).
