"""Service configuration, read from environment variables (or a .env file)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- AWS ---
    aws_region: str = "us-east-1"
    aws_access_key_id: str | None = None      # empty -> normal AWS credential chain
    aws_secret_access_key: str | None = None
    aws_endpoint_url: str | None = None  # one endpoint for both S3 and SQS (e.g. LocalStack)
    s3_endpoint: str | None = None       # per-service endpoints (local: MinIO / ElasticMQ);
    sqs_endpoint: str | None = None      # each overrides aws_endpoint_url
    jobs_queue_url: str = ""
    results_queue_url: str = ""

    # --- Model ---
    # Empty MODEL_PATH -> use the 320n model bundled with the nudenet package.
    model_path: str | None = "models/640m.onnx"
    model_resolution: int = 640  # 320 for 320n.onnx, 640 for 640m.onnx

    # --- Processing ---
    batch_size: int = 16          # frames per inference batch
    download_threads: int = 16    # parallel S3 downloads
    max_frames: int = 600         # safety cap per job
    early_stop: bool = True       # stop at the first failing detection

    # --- SQS ---
    wait_time_seconds: int = 20       # long polling
    visibility_timeout: int = 300     # seconds; extended while a job runs
    max_receive_count: int = 3        # must match the DLQ redrive policy
    idempotency_cache_size: int = 10_000


settings = Settings()
