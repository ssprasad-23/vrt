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

Nothing in the app sends jobs yet: `transcode` does not publish to `moderation-jobs`, and nothing consumes `moderation-results`.
