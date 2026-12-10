"""S3-compatible media URL helpers shared by the API and worker."""
import boto3
from botocore.config import Config
from app.config import settings


def storage_client():
    required = {
        "AWS_ENDPOINT_URL_S3": settings.aws_endpoint_url_s3,
        "AWS_ACCESS_KEY_ID": settings.aws_access_key_id,
        "AWS_SECRET_ACCESS_KEY": settings.aws_secret_access_key,
        "AWS_S3_BUCKET": settings.aws_s3_bucket,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError("Object storage is not configured; missing: " + ", ".join(missing))
    return boto3.client(
        "s3",
        endpoint_url=settings.aws_endpoint_url_s3,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.aws_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def create_playback_url(key: str, expires_seconds: int = 3600) -> str:
    return storage_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.aws_s3_bucket, "Key": key},
        ExpiresIn=expires_seconds,
    )
