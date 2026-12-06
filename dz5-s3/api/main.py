import csv
import io
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, unquote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import Depends, FastAPI, File, Header, UploadFile
from fastapi.responses import JSONResponse

S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "http://localhost:9000")
BUCKET = os.environ.get("S3_BUCKET", "docvault")
PRESIGN_TTL = 3600
API_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")

s3 = boto3.client(
    "s3",
    endpoint_url=S3_ENDPOINT,
    aws_access_key_id=os.environ.get("S3_ACCESS_KEY", "minioadmin"),
    aws_secret_access_key=os.environ.get("S3_SECRET_KEY", "minioadmin"),
    config=Config(signature_version="s3v4"),
    region_name="us-east-1",
)

app = FastAPI(title="DocVault API")


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


@app.exception_handler(ApiError)
def api_error_handler(_, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={"error": exc.code})


def api_key(x_api_key: str | None = Header(default=None)) -> str:
    if not x_api_key or not API_KEY_RE.match(x_api_key):
        raise ApiError(401, "UNAUTHORIZED")
    return x_api_key


def original_key(owner: str, doc_id: str) -> str:
    return f"docs/{owner}/originals/{doc_id}.pdf"


def owner_from_key(key: str) -> str:
    parts = key.split("/")
    if parts[0] == "docs" and len(parts) > 1:
        return parts[1]
    return parts[0]


@app.post("/api/v1/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), owner: str = Depends(api_key)):
    filename = file.filename or ""
    if file.content_type != "application/pdf" or not filename.lower().endswith(".pdf"):
        raise ApiError(415, "UNSUPPORTED_FORMAT")

    doc_id = str(uuid.uuid4())
    s3.put_object(
        Bucket=BUCKET,
        Key=original_key(owner, doc_id),
        Body=await file.read(),
        ContentType="application/pdf",
        # в метаданных S3 допустим только ASCII, поэтому кириллица в имени экранируется
        Metadata={"owner": owner, "filename": quote(filename)},
        Tagging="type=original&visibility=private",
    )
    return {"doc_id": doc_id, "filename": filename}


@app.get("/api/v1/documents")
def list_documents(owner: str = Depends(api_key)):
    prefix = f"docs/{owner}/originals/"
    documents = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            meta = s3.head_object(Bucket=BUCKET, Key=key).get("Metadata", {})
            documents.append({
                "doc_id": key[len(prefix):].removesuffix(".pdf"),
                "filename": unquote(meta.get("filename", "")),
                "size": obj["Size"],
                "uploaded_at": obj["LastModified"].isoformat(),
            })
    return {"documents": documents}


@app.get("/api/v1/documents/{doc_id}/url")
def document_url(doc_id: str, owner: str = Depends(api_key)):
    key = original_key(owner, doc_id)
    try:
        head = s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError:
        raise ApiError(404, "NOT_FOUND")
    if head.get("Metadata", {}).get("owner") != owner:
        raise ApiError(403, "FORBIDDEN")
    url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=PRESIGN_TTL)
    return {"url": url, "expires_in": PRESIGN_TTL}


@app.post("/api/v1/analytics/rebuild")
def rebuild_analytics(_: str = Depends(api_key)):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["owner", "type", "size_bytes"])
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            meta = s3.head_object(Bucket=BUCKET, Key=key).get("Metadata", {})
            tags = {t["Key"]: t["Value"]
                    for t in s3.get_object_tagging(Bucket=BUCKET, Key=key)["TagSet"]}
            writer.writerow([
                meta.get("owner") or owner_from_key(key),
                tags.get("type", "none"),
                obj["Size"],
            ])

    report_key = f"analytics/{datetime.now(timezone.utc):%Y-%m-%d}/audit_report.csv"
    s3.put_object(Bucket=BUCKET, Key=report_key, Body=buf.getvalue().encode(),
                  ContentType="text/csv")
    return {"status": "ok", "key": report_key}
