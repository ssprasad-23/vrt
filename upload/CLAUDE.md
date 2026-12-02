# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
npm start        # run server
npm run dev      # run server with auto-reload (node --watch)
```

No test runner is configured (`npm test` is a placeholder that exits with an error).

## Architecture

Express 5 REST API using ES modules (`"type": "module"` — use `import`/`export` throughout). Structure mirrors the sibling `auth` service (`../auth`).

**Request flow**: `server.js` → `src/routes/videoRouters.js` → `src/middleware/authenticate.js` (gateway-secret check) → `src/controller/videoController.js` → `src/models/videoModels.js` (Postgres) / `src/utility/s3.js` (S3 presigned URLs). Routes are mounted at `/` in `server.js`, so paths are defined by the router itself (`GET /videos`, `POST /videos/upload-init`, `POST /videos/:id/complete`, `GET /videos/:id`, `DELETE /videos/:id`, `POST /videos/:id/report`).

**Startup sequence** (`server.js`): verifies DB connectivity with `SELECT 1`, calls `initDb()` (`src/data/createTable.js`) to create the `videos` table if absent, then starts the HTTP server. A centralized error-handling middleware (last `app.use` in `server.js`) catches anything passed to `next(err)` from controllers and responds with a generic 500.

**Auth**: this service no longer verifies JWTs at all — the `gateway` service does that once, up front, and forwards the caller's identity as trusted headers. `src/middleware/authenticate.js` just checks `x-gateway-secret` matches `GATEWAY_SECRET` (must equal the gateway's value) and reads `req.user = { userId }` off `x-user-id` — no `jsonwebtoken` dependency, no `ACCESS_TOKEN_SECRET` here anymore. See `gateway/CLAUDE.md` for the full auth model.

**Database** (`src/config/configDB.js`): exports a single `pg.Pool` instance. The service owns only its `videos` and `video_reports` tables and treats other services' tables as off-limits (no cross-service foreign keys; `videos.user_id` is a plain integer). Locally every service points at the same Postgres database; `feed` reads `videos` from it. Configured via `.env`: `DB_USER`, `DB_HOST`, `DB_DATABASE`, `DB_PORT`, plus `PORT` for the HTTP server.

**Schema** (`src/data/videosTable.sql`): `videos` table (`original_s3_key` = the upload's key in the private `original` bucket, `h264_s3_key` / `av1_s3_key` = the encoded files' keys in the public `media` bucket, each NULL until that output finishes (H.264 lands first; it's what the feed serves), `video_id VARCHAR(12) PRIMARY KEY`, `status`: `pending` (waiting for the file) → `uploaded` (queued/transcoding) → `ready` (H.264 saved — set by `setEncodedKey`) or `failed` with a user-facing `failure_reason`) with a `BEFORE UPDATE` trigger that auto-sets `updated_at`. `initDb()` checks for table existence before running the SQL (idempotent); on an existing table it also migrates the old single `transcoded_s3_key` column (always AV1) to `av1_s3_key` and adds `h264_s3_key`. Postgres can only append columns, so on a migrated table `h264_s3_key` lands last; the local dev table was rebuilt once (rows copied out, table recreated from `videosTable.sql`, rows copied back) so it sits right before `av1_s3_key` as in the SQL file. Column order is cosmetic — queries name their columns.

**S3** (`src/utility/s3.js`): `buildVideoKey(videoId)` builds the object key `{videoId}/{videoId}_original.mp4` in the `original` bucket (`S3_BUCKET_NAME`) — one folder per video, mirroring the transcode service's `{videoId}/{videoId}_AV1_{N}_{size}MB.mp4` in `media`; `generateUploadUrl(key, contentType)` returns just the presigned `PUT` URL string for that key. The `videoId` itself is minted once in `initUpload` (`videoController.js`, `generateVideoId()` in `src/utility/videoId.js`: 9 random bytes as a 12-char base64url string) and reused both for the S3 key and as the DB row's `video_id` (`VARCHAR(12)`, not `SERIAL`) — one id, no reconciliation needed between the two. The actual file bytes never pass through this server — the client uploads directly to S3 with the presigned URL. `S3_ENDPOINT` (for MinIO), `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME` are all present in local `.env`; optional `UPLOAD_URL_EXPIRY_SECONDS` (default 900) is not currently set.

**Response shape**: `videoController.js` uses a `handleResponse(res, status, message, data)` helper, matching the auth service's convention — keep using it for consistency rather than calling `res.json` directly.

## Services

One of the services in this monorepo (see `../README.md`). Identity comes from `auth` via the `gateway`.

| Service | Path | Port | Language/Runtime | Depends on | Owns data |
|---|---|---|---|---|---|
| video upload service | `upload/`, entry `server.js` | `PORT` (from `.env`) | Node.js, ES modules, Express 5 | PostgreSQL via `pg.Pool` (`src/config/configDB.js`); S3 via AWS SDK v3; the `gateway` service for identity (shared `GATEWAY_SECRET`, no direct call) | `videos` table |

## Data flow for key use cases

**Init upload** (`POST /videos/upload-init`, protected): `videoRouters.js` → `authenticate` → `initUpload` (`videoController.js`), which takes `{ description, category }` (plus optional client-reported `sizeBytes`/`durationSeconds`, rejected early with 413/400 when over the limits in `src/config/uploadLimits.js` — `MAX_UPLOAD_MB` env, default 500, and 60s) from the body, mints one `videoId = generateVideoId()`, derives `filename = ${videoId}.mp4` and a hardcoded `contentType = 'video/mp4'`, builds `s3Key` via `buildVideoKey` (`s3.js`), inserts the pending row via `createVideoService` (`videoModels.js`, `INSERT ... status='pending'`, PK = `videoId`), then gets a presigned `PUT` URL via `generateUploadUrl` (`s3.js`) → `201` with `{ videoId, uploadUrl }`. Fully implemented.

**Client uploads directly to S3** using `uploadUrl` — bypasses this server entirely.

**Complete upload** (`POST /videos/:id/complete`, protected): `completeUpload` → `findVideoById` → `404` if missing or not owned by the caller, `409` if not `pending` → `400` if the object isn't in the bucket yet (`getUploadedSize`, HeadObject) → `413` if it's over `MAX_UPLOAD_BYTES` (a presigned PUT can't cap size, so this is the real check: the object is deleted and the row marked `failed`) → `sendTranscodeJob(videoId, original_s3_key)` (`src/sqs/outgoing.js`) queues `{ videoId, key }` on the transcode SQS queue → `markVideoUploaded` (`status='uploaded'`, `uploaded_at=now()`) → `200` with the updated row. The send happens *before* the status update on purpose: if SQS is down the row stays `pending` and the client can just retry `/complete` (a duplicate message from a retry is harmless — the transcode worker skips completed jobs).

**My videos / delete** (`GET /videos`, `DELETE /videos/:id`, both protected): `listMyVideos` returns the caller's uploads (`findVideosByUser`, newest first, up to 100) with `h264Key` and a `thumbnailKey` (first preview frame, named like transcode's `buildFrameKey`), both `null` until the H.264 encode is saved. `deleteVideo` → `404` if not the caller's, `409` while `pending`/`uploaded` → `deleteVideoById` (row first, so it leaves the feed) → `deleteVideoObjects` (`s3.js`: everything under `{videoId}/` in the original and media buckets).

**Report a video** (`POST /videos/:id/report`, protected): `reportVideo` → `400` unless `reason` is `sexual` / `child_safety` / `hate_harassment_violence` → `404` if the video is missing or not `ready` → `400` for your own video → `addVideoReport` (`videoModels.js`, `INSERT ... ON CONFLICT DO NOTHING`) → `201`, or `200` "already reported" on a repeat. `video_reports` (`src/data/videoReportsTable.sql`, `PRIMARY KEY (video_id, reporter_id)`, `video_id` references `videos` with `ON DELETE CASCADE`) is created by `initDb()` on every boot (`IF NOT EXISTS`). Reports are only recorded: nothing hides a reported video yet.

**Delete a user's data** (`DELETE /internal/users/:userId`, service-to-service): `requireInternalSecret` (`x-internal-secret` = `INTERNAL_SECRET`, else `403`) → `deleteUserData` → `409` and nothing deleted if `hasProcessingVideos` (`uploaded`; `pending` within the upload link's lifetime; or `ready` without AV1 for under 30 minutes) → for each video, `deleteVideoObjects` **then** `deleteVideoById` (so a failure can be retried) → `deleteReportsByUser` → `200`. Called by `auth` on account deletion; the gateway doesn't proxy it.

Full step-by-step tables live in `UPLOAD_FLOW.md`.

## Event/message contracts

**Produces** to the transcode SQS queue (`TRANSCODE_QUEUE_URL`), consumed by the `transcode` service's worker: `{ "videoId": "<12-char id>", "key": "<videoId>/<videoId>_original.mp4" }` — `key` is the object key in `S3_BUCKET_NAME`. Sent once per successful `/complete`.

**Consumes** `{ "videoId", "codec", "outputKey" }` from `TRANSCODE_COMPLETED_QUEUE_URL` (ElasticMQ queue `av1-transcode-completed`), sent by the transcode worker once per output as each finishes (`codec` `h264` first, then `av1`). `src/sqs/incoming.js` (started in `server.js` after `initDb()`) saves `outputKey` in that codec's column via `setEncodedKey` (`videoModels.js`), which maps codec → column through the `ENCODED_KEY_COLUMNS` whitelist so message content never reaches the SQL. An unknown codec is logged and acked; a message with no `codec` (old format) is treated as `av1`. SQS client in `src/config/sqsConfig.js` (`SQS_ENDPOINT` points it at ElasticMQ locally).

**Moderation** (`videos.moderation_status`: `pending` → `pass`/`fail`/`error`, plus `moderation_result` and `moderated_at`): `startModerationResultsConsumer()` (`src/sqs/incoming.js`) reads `{ job_id, verdict, ... }` from `MODERATION_RESULTS_QUEUE_URL` (required at startup) and calls `setModerationResult` (`fail` is final; `error` only replaces `pending`). `toOwnerStatus` (`videoController.js`) folds it into the status the app sees: `fail`/`error` show as `failed` with a reason and no media links, and a `ready` video still `pending` shows as `uploaded`. Reporting requires `pass`. The delete guard uses the stored `status`. `createTable.js` marks pre-existing rows `pass` when it first adds the columns. `error` videos are not retried.

## Where things live

- Route definitions → `src/routes/videoRouters.js`
- Request handling / response shaping → `src/controller/videoController.js`
- DB queries (videos) → `src/models/videoModels.js`
- DB connection pool → `src/config/configDB.js`
- S3 key generation + presigned URL generation → `src/utility/s3.js`
- SQS client config → `src/config/sqsConfig.js`; sending transcode jobs → `src/sqs/outgoing.js`; receiving finished encodes → `src/sqs/incoming.js`
- Table creation on startup → `src/data/createTable.js`, SQL in `src/data/videosTable.sql` and `src/data/videoReportsTable.sql`
- Trust-the-gateway auth middleware (checks `x-gateway-secret`, reads identity off `x-user-id`) → `src/middleware/authenticate.js`
- Service-to-service secret check → `src/middleware/requireInternalSecret.js`
- Server bootstrap, DB health check, global error handler → `server.js`

## Local dev / run instructions

Requires a running PostgreSQL instance, a local S3-compatible store (MinIO), and a `.env` file with: `DB_USER`, `DB_HOST`, `DB_DATABASE`, `DB_PORT`, `PORT`, `GATEWAY_SECRET` (must match the `gateway` service), `INTERNAL_SECRET` (must match `auth`), plus `S3_ENDPOINT`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME` (optionally `UPLOAD_URL_EXPIRY_SECONDS`, default 900, and `S3_MEDIA_BUCKET_NAME`, default `media`, which `DELETE /videos/:id` also clears) for `src/utility/s3.js`, plus `TRANSCODE_QUEUE_URL` and `SQS_ENDPOINT` (ElasticMQ locally) for queuing transcode jobs — without `TRANSCODE_QUEUE_URL`, `/complete` returns 500 and the video stays `pending`. Then:

```bash
npm start        # run server
npm run dev      # run server with auto-reload (node --watch)
```

`server.js` creates the `videos` table on boot if it doesn't already exist — no separate migration step needed.

## Known issues

- `completeUpload` checks the object exists and is within `MAX_UPLOAD_BYTES` before queuing, but an oversized file sits in the bucket until `/complete` is called (an abandoned one is never cleaned up). Content is only checked by the transcode service (unreadable or over-60s videos come back as `failed`). No S3 event notification.
- **Status** (`GET /videos/:id`, owner only, 404 otherwise) → `{ videoId, status, failureReason }` — the app polls it after an upload. The completed-queue consumer (`src/sqs/incoming.js`) also accepts `{ videoId, status: 'failed', reason }` from the transcode service and calls `markVideoFailed`, which only moves `pending`/`uploaded` rows, so a late AV1 failure can't un-publish a `ready` video.