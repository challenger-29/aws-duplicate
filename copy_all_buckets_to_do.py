#!/usr/bin/env python3
import argparse
import os
import sys
from urllib.parse import urlparse
from botocore.config import Config
from botocore.exceptions import ClientError
from boto3.s3.transfer import TransferConfig
import boto3
from dotenv import load_dotenv


MULTIPART_CHUNK_SIZE = 64 * 1024 * 1024


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def required_env(name):
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def validate_endpoint(name, endpoint, bucket_name=None):
    parsed = urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SystemExit(f"{name} must be a full endpoint URL, for example https://fra1.digitaloceanspaces.com")

    if bucket_name and parsed.netloc.startswith(f"{bucket_name}."):
        raise SystemExit(
            f"{name} should be the regional endpoint, not the bucket endpoint. "
            f"Use https://fra1.digitaloceanspaces.com and keep DO_SPACES_BUCKET={bucket_name}."
        )


def s3_client(endpoint, access_key, secret_key, region):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 10, "mode": "standard"},
        ),
    )


def iter_buckets(source, explicit_buckets):
    if explicit_buckets:
        yield from explicit_buckets
        return

    response = source.list_buckets()
    for bucket in response.get("Buckets", []):
        yield bucket["Name"]


def iter_objects(client, bucket):
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for item in page.get("Contents", []):
            yield item


def dest_key_for(source_bucket, source_key):
    return f"{source_bucket}/{source_key}"


def should_skip(dest, dest_bucket, dest_key, source_size):
    try:
        head = dest.head_object(Bucket=dest_bucket, Key=dest_key)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise

    return head.get("ContentLength") == source_size


def extra_args_from_source_object(source_object):
    extra = {}
    if source_object.get("ContentType"):
        extra["ContentType"] = source_object["ContentType"]
    if source_object.get("ContentEncoding"):
        extra["ContentEncoding"] = source_object["ContentEncoding"]
    if source_object.get("CacheControl"):
        extra["CacheControl"] = source_object["CacheControl"]
    if source_object.get("Metadata"):
        extra["Metadata"] = source_object["Metadata"]
    return extra


def copy_object(source, dest, source_bucket, dest_bucket, item, dry_run=False, skip_existing=True):
    source_key = item["Key"]
    source_size = item["Size"]
    dest_key = dest_key_for(source_bucket, source_key)

    if skip_existing and should_skip(dest, dest_bucket, dest_key, source_size):
        print(f"skip  s3://{source_bucket}/{source_key} -> s3://{dest_bucket}/{dest_key}")
        return "skipped"

    print(f"copy  s3://{source_bucket}/{source_key} -> s3://{dest_bucket}/{dest_key}")
    if dry_run:
        return "planned"

    source_object = source.get_object(Bucket=source_bucket, Key=source_key)
    body = source_object["Body"]
    extra_args = extra_args_from_source_object(source_object)

    try:
        dest.upload_fileobj(
            body,
            dest_bucket,
            dest_key,
            ExtraArgs=extra_args or None,
            Config=TransferConfig(
                multipart_threshold=MULTIPART_CHUNK_SIZE,
                multipart_chunksize=MULTIPART_CHUNK_SIZE,
                use_threads=False,
            ),
        )
    finally:
        body.close()

    return "copied"


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Stream all objects from an S3-compatible endpoint into one "
            "DigitalOcean Spaces bucket. Objects are stored under "
            "<source-bucket>/<source-key>."
        )
    )
    parser.add_argument(
        "--bucket",
        action="append",
        dest="buckets",
        help=(
            "Source bucket to copy. Repeat to copy multiple buckets. Defaults to SOURCE_BUCKETS, "
            "or all listable buckets when SOURCE_BUCKETS is unset."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=env_bool("DRY_RUN"),
        help="Print work without copying bytes. Can also be set with DRY_RUN=true.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=env_bool("OVERWRITE"),
        help="Copy even when the destination object already exists with the same size.",
    )
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()
    if not args.buckets and os.getenv("SOURCE_BUCKETS"):
        args.buckets = [bucket.strip() for bucket in os.getenv("SOURCE_BUCKETS", "").split(",") if bucket.strip()]

    source_endpoint = required_env("S3_ENDPOINT")
    dest_bucket = required_env("DO_SPACES_BUCKET")
    dest_endpoint = required_env("DO_SPACES_ENDPOINT")
    validate_endpoint("S3_ENDPOINT", source_endpoint)
    validate_endpoint("DO_SPACES_ENDPOINT", dest_endpoint, dest_bucket)

    print("Starting transfer")
    print(f"Source endpoint: {source_endpoint}")
    print(f"Destination: s3://{dest_bucket}")
    print(f"Mode: {'dry run' if args.dry_run else 'copy'}")
    print(f"Existing objects: {'overwrite' if args.overwrite else 'skip when size matches'}")

    source = s3_client(
        endpoint=source_endpoint,
        access_key=required_env("S3_ACCESS_KEY"),
        secret_key=required_env("S3_SECRET_KEY"),
        region=os.getenv("S3_REGION", "us-east-1"),
    )
    dest = s3_client(
        endpoint=dest_endpoint,
        access_key=required_env("DO_SPACES_ACCESS_KEY"),
        secret_key=required_env("DO_SPACES_SECRET_KEY"),
        region=os.getenv("DO_SPACES_REGION", "us-east-1"),
    )

    totals = {"copied": 0, "skipped": 0, "planned": 0, "failed": 0}
    for bucket in iter_buckets(source, args.buckets):
        print(f"\nBucket: {bucket}")
        for item in iter_objects(source, bucket):
            try:
                result = copy_object(
                    source,
                    dest,
                    bucket,
                    dest_bucket,
                    item,
                    dry_run=args.dry_run,
                    skip_existing=not args.overwrite,
                )
                totals[result] += 1
            except Exception as exc:
                totals["failed"] += 1
                print(f"fail  s3://{bucket}/{item['Key']}: {exc}", file=sys.stderr)

    print(
        "\nDone: "
        f"{totals['copied']} copied, "
        f"{totals['skipped']} skipped, "
        f"{totals['planned']} planned, "
        f"{totals['failed']} failed"
    )
    return 1 if totals["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
