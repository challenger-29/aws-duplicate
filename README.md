# S3 to DigitalOcean Spaces Transfer

Streams objects from an S3-compatible source endpoint into one DigitalOcean Spaces bucket. It does not write object files to local disk, but all bytes pass through the machine running the script.

## Railway

This repository is configured as a Railway worker job:

- `Dockerfile` pins the Python runtime.
- `railway.json` forces the Dockerfile builder.
- `healthcheckPath` is `null` because this is not a web server.
- `restartPolicyType` is `NEVER` so a completed migration does not loop forever.
- `region` is `europe-west4-drams3a`, Railway's Amsterdam region, which is close to Hetzner `nbg1` and DigitalOcean `fra1`.

Set these Railway variables:

```env
S3_ENDPOINT=https://nbg1.your-objectstorage.com
S3_ACCESS_KEY=source-access-key
S3_SECRET_KEY=source-secret-key
S3_REGION=us-east-1

DO_SPACES_ENDPOINT=https://fra1.digitaloceanspaces.com
DO_SPACES_ACCESS_KEY=digitalocean-spaces-access-key
DO_SPACES_SECRET_KEY=digitalocean-spaces-secret-key
DO_SPACES_REGION=fra1
DO_SPACES_BUCKET=pgdumptemp
```

Optional variables:

```env
DRY_RUN=true
OVERWRITE=false
SOURCE_BUCKETS=lb2ai,lb2-artifacts
```

Leave `SOURCE_BUCKETS` unset to copy every source bucket that the source credentials can list.

## Local

```bash
pip install -r requirements.txt
./copy_all_buckets_to_do.py --dry-run
./copy_all_buckets_to_do.py
```

Objects are written under the source bucket name:

```text
s3://pgdumptemp/source-bucket-name/original/object/key
```
