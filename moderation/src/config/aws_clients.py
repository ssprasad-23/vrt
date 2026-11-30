"""boto3 clients for SQS and S3, built from settings.

Locally S3_ENDPOINT points at MinIO and SQS_ENDPOINT at ElasticMQ; leave both unset for real AWS.
"""
import boto3

from src.config.settings import settings


def _client(service: str, endpoint: str | None):
    return boto3.client(
        service,
        region_name=settings.aws_region,
        endpoint_url=endpoint or settings.aws_endpoint_url or None,
        aws_access_key_id=settings.aws_access_key_id or None,
        aws_secret_access_key=settings.aws_secret_access_key or None,
    )


def make_sqs_client():
    return _client("sqs", settings.sqs_endpoint)


def make_s3_client():
    return _client("s3", settings.s3_endpoint)
