#!/usr/bin/env python3
"""Печатает lifecycle бакета docvault так, как его видит boto3 в check.py."""
import json

import boto3
from botocore.config import Config

s3 = boto3.client(
    "s3", endpoint_url="http://minio:9000",
    aws_access_key_id="minioadmin", aws_secret_access_key="minioadmin",
    config=Config(signature_version="s3v4"), region_name="ru-central1",
)
rules = s3.get_bucket_lifecycle_configuration(Bucket="docvault")["Rules"]
print(json.dumps(rules, indent=2, default=str))
