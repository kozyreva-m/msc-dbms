import csv
import io
import os
import re
import uuid
from datetime import datetime, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse

S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "http://localhost:9000")
BUCKET = "docvault"
PRESIGN_TTL = 3600
API_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")

s3 = boto3.client(
    "s3",
    endpoint_url=S3_ENDPOINT,
    aws_access_key_id="minioadmin",
    aws_secret_access_key="minioadmin",
    config=Config(signature_version="s3v4"),
    region_name="us-east-1",
)

app = FastAPI(title="DocVault API")


def api_key(x_api_key: str | None = Header(default=None)) -> str:
    if not x_api_key or not API_KEY_RE.match(x_api_key):
        raise HTTPException(status_code=401)
    return x_api_key


@app.post("/api/v1/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), owner: str = Depends(api_key)):
    filename = file.filename or ""
    if file.content_type != "application/pdf" or not filename.endswith(".pdf"):
        return JSONResponse(status_code=415, content={"error": "UNSUPPORTED_FORMAT"})

    doc_id = str(uuid.uuid4())
    s3.put_object(
        Bucket=BUCKET,
        Key=f"docs/{owner}/originals/{doc_id}.pdf",
        Body=await file.read(),
        ContentType="application/pdf",
        Metadata={"owner": owner, "filename": filename},
        Tagging="type=original&visibility=private",
    )
    return {"doc_id": doc_id, "filename": filename}


@app.get("/api/v1/documents")
def list_documents(owner: str = Depends(api_key)):
    prefix = f"docs/{owner}/originals/"
    documents = []
    for obj in s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", []):
        key = obj["Key"]
        meta = s3.head_object(Bucket=BUCKET, Key=key)["Metadata"]
        documents.append({
            "doc_id": key[len(prefix):].removesuffix(".pdf"),
            "filename": meta.get("filename", ""),
            "size": obj["Size"],
            "uploaded_at": obj["LastModified"].isoformat(),
        })
    return {"documents": documents}


@app.get("/api/v1/documents/{doc_id}/url")
def document_url(doc_id: str, owner: str = Depends(api_key)):
    key = f"docs/{owner}/originals/{doc_id}.pdf"
    try:
        head = s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError:
        raise HTTPException(status_code=404)
    if head["Metadata"].get("owner") != owner:
        raise HTTPException(status_code=403)
    url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=PRESIGN_TTL)
    return {"url": url, "expires_in": PRESIGN_TTL}


@app.post("/api/v1/analytics/rebuild")
def rebuild_analytics(_: str = Depends(api_key)):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["owner", "type", "size_bytes"])
    for obj in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        key = obj["Key"]
        head = s3.head_object(Bucket=BUCKET, Key=key)
        tags = {t["Key"]: t["Value"]
                for t in s3.get_object_tagging(Bucket=BUCKET, Key=key)["TagSet"]}
        owner = head["Metadata"].get("owner")
        if not owner and key.startswith("docs/"):
            owner = key.split("/")[1]
        writer.writerow([owner or "", tags.get("type", ""), head["ContentLength"]])

    report_key = f"analytics/{datetime.now(timezone.utc):%Y-%m-%d}/audit_report.csv"
    s3.put_object(Bucket=BUCKET, Key=report_key, Body=buf.getvalue().encode())
    return {"status": "ok", "key": report_key}
