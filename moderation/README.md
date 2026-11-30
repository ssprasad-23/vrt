# moderation-service

Python worker that moderates video frames with [NudeNet](https://github.com/notAI-tech/NudeNet).

```
ffmpeg service ──► S3 (frames) ──► SQS moderation-jobs ──► this worker (NudeNet)
                                                                  │
backend ◄──────── SQS moderation-results ◄────────────────────────┘
```

## Message contract

**Input** (`moderation-jobs`), one message per video:
```json
{"job_id": "vid_123", "bucket": "frames", "prefix": "vid_123/", "fps": 1}
```
Send either `prefix`, which moderates every image under it in name order, or `keys`, an explicit list of frame keys. `fps` is optional. It's used to fill in `timestamp_s` for each detection.

**Output** (`moderation-results`):
```json
{
  "job_id": "vid_123",
  "verdict": "fail",
  "max_score": 0.91,
  "policy_version": "v2",
  "frames_processed": 14,
  "stopped_early": true,
  "duration_ms": 2310,
  "detections": [
    {"label": "FEMALE_BREAST_EXPOSED", "score": 0.91, "frame_key": "vid_123/00012.jpg",
     "timestamp_s": 11.0, "box": [120, 340, 80, 95]}
  ]
}
```
`verdict` is one of:
- `pass`: no flagged label reached its threshold.
- `fail`: at least one flagged label scored at or above its threshold.
- `error`: sent only after the final retry. After that the job goes to the dead-letter queue.

## Quick start

Needs Python 3.13, plus MinIO and ElasticMQ running (see the root [README](../README.md)).

```bash
# 1. Create .venv, install dependencies, download the model (~100 MB)
npm run setup

# 2. Settings: fill in the MinIO credentials
cp .env.example .env

# 3. Create the queues (repeat whenever ElasticMQ restarts)
npm run setup:queues

# 4. Run the worker, restarting on code changes (`npm start` for no reload)
npm run dev

# Tests: no AWS or model needed (fake S3/SQS via moto)
npm test
```

From the repo root, `npm run dev` starts it along with the other services (`npm run dev:moderation` for just this one).

The commands below use the virtualenv, so run `source .venv/bin/activate` first.

To quickly check images locally (no AWS needed), drop them in `test_images/` and run:
```bash
python -m test                         # same thing, shorter; add --all for every detection, --json for JSON
```

To test end to end, run the worker in one terminal. In a second one, put a few `.jpg` frames in `test_images/` and run:
```bash
python -m scripts.send_test_job ./test_images --bucket <a-private-bucket> --fps 1
```

## Creating the queues in AWS (one time, dev account)

```bash
# dead-letter queue
aws sqs create-queue --queue-name moderation-jobs-dlq
DLQ_ARN=$(aws sqs get-queue-attributes \
  --queue-url "$(aws sqs get-queue-url --queue-name moderation-jobs-dlq --query QueueUrl --output text)" \
  --attribute-names QueueArn --query Attributes.QueueArn --output text)

# jobs queue: after 3 failed attempts a message moves to the DLQ
aws sqs create-queue --queue-name moderation-jobs --attributes "{
  \"VisibilityTimeout\": \"300\",
  \"RedrivePolicy\": \"{\\\"deadLetterTargetArn\\\":\\\"$DLQ_ARN\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"
}"

# results queue
aws sqs create-queue --queue-name moderation-results
```

The worker's IAM user or role needs these permissions:
- `sqs:ReceiveMessage`, `sqs:DeleteMessage` and `sqs:ChangeMessageVisibility` on the jobs queue
- `sqs:SendMessage` on the results queue
- `s3:GetObject` and `s3:ListBucket` on the frames bucket

## Where things live

| What | Where |
|---|---|
| Which labels are flagged + thresholds | `src/services/policy.py` → `TARGET_LABELS` |
| Model file | `models/` (`MODEL_PATH` in `.env`) |
| Settings | `src/config/settings.py` (overridden by env vars / `.env`) |
| SQS job consumer | `src/sqs/incoming.py` |
| Sending results | `src/sqs/outgoing.py` |
| Moderation pipeline (frames → detect → verdict) | `src/services/moderation_service.py` |
| S3 frame listing/download | `src/utility/s3.py` |
| SQS/S3 clients | `src/config/aws_clients.py` |
| Entrypoint | `server.py` |
| Dev scripts (model download, queue setup, test job, threshold tuning) | `scripts/` |

### Add a label
Add one line to `TARGET_LABELS` in `src/services/policy.py`, then bump `POLICY_VERSION`:
```python
"BUTTOCKS_EXPOSED": 0.50,   # score >= 0.50 fails
```
The name must be one of `NUDENET_LABELS` in `src/utility/detector.py`. If it isn't, the service refuses to start.

### Change thresholds without a code change
Set an env var of the form `THRESHOLD_<LABEL>=<fail threshold>`. For example, `THRESHOLD_FEMALE_BREAST_EXPOSED=0.5`.

### Swap the model
1. Put the `.onnx` file in `models/`.
2. Set `MODEL_PATH` and `MODEL_RESOLUTION` in `.env`. Use 320 for `320n.onnx` and 640 for `640m.onnx`. Leave `MODEL_PATH` empty to use the 320n model bundled with the package.
3. Re-tune the thresholds (see below), because different models give different scores.

A model that isn't from the NudeNet family needs its own detector class with the same `detect_batch` interface.

## Tuning thresholds
1. Put hand-labeled frames in `data/explicit/` (should be flagged) and `data/safe/` (should not be).
2. Run:
   ```bash
   .venv/bin/python -m scripts.tune_thresholds data/
   .venv/bin/python -m scripts.tune_thresholds data/ --compare models/320n.onnx:320 models/640m.onnx:640
   ```

For each label, the output shows:
- the score distribution on your content
- candidate fail thresholds (one that catches enough explicit frames, one that limits false positives)
- the current catch rate and false-positive rate
- milliseconds per frame

## Production notes
- **Model file:** for stability, host your own copy of the model (for example, `MODEL_URL=s3://... ./scripts/download_model.sh`).
- **Deployment:** Docker isn't set up yet. When you add it, base the image on Python 3.11 and copy `models/640m.onnx` into the image.
- **Scaling:** autoscale workers on the jobs queue's `ApproximateNumberOfMessagesVisible`.
- **Dead-letter queue:** set `maxReceiveCount` to match `MAX_RECEIVE_COUNT` (default 3).
- **Duplicate jobs:** the worker skips repeated `job_id`s using a cache in each process's memory. With many workers, dedupe in your DB or in Redis instead.
- **Frames:** frames are held in memory and never written to disk. Add an S3 lifecycle rule to delete them after a few days.
- **NudeNet errors:** NudeNet produces false positives and misses detections, so consider a human appeal or spot-check queue for `fail` results.
