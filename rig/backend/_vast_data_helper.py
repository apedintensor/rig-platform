#!/usr/bin/env python3
"""Download training data from R2 if not already present.

Uploaded to Vast instance by rig.backend.vast.launch().
Exit code 0 = data ready. Non-zero = failure.
Prints JSON result to stdout for structured parsing.

Env vars required:
  CONTINUATION_DATA  - local path on instance (default: /data/data.parquet)
  R2_DATA_KEY        - R2 object key to download
  R2_BUCKET          - R2 bucket name (default: sn97-checkpoints)
  R2_ENDPOINT        - R2/S3 endpoint URL
  R2_ACCESS_KEY_ID   - R2 access key
  R2_SECRET_ACCESS_KEY - R2 secret key
"""
import json
import os
import sys

data_path = os.environ.get("CONTINUATION_DATA", "/data/data.parquet")
r2_key = os.environ.get("R2_DATA_KEY", "")
r2_bucket = os.environ.get("R2_BUCKET", "sn97-checkpoints")

# Check if already exists
if os.path.exists(data_path) and os.path.getsize(data_path) > 0:
    size = os.path.getsize(data_path)
    print(json.dumps({"status": "exists", "path": data_path, "size_bytes": size}))
    sys.exit(0)

if not r2_key:
    print(json.dumps({"status": "error", "error": "R2_DATA_KEY not set and file not found"}))
    sys.exit(1)

# Download from R2
try:
    import boto3
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    )
    s3.download_file(r2_bucket, r2_key, data_path)
except Exception as e:
    print(json.dumps({"status": "error", "error": str(e)}))
    sys.exit(1)

size = os.path.getsize(data_path)
if size == 0:
    print(json.dumps({"status": "error", "error": "downloaded file is empty"}))
    sys.exit(1)

print(json.dumps({"status": "downloaded", "path": data_path, "size_bytes": size}))
