import asyncio
import os
from pathlib import Path

import boto3


class S3StorageService:
    def __init__(self):
        self.bucket = os.getenv("S3_BUCKET_NAME")
        self.region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")

        if not self.bucket:
            raise RuntimeError("S3_BUCKET_NAME is not configured.")

        self.client = boto3.client("s3", region_name=self.region)

    def upload_file(self, file_path: str, object_key: str):
        self.client.upload_file(file_path, self.bucket, object_key)

    def download_file(self, object_key: str, destination: str):
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, object_key, destination)

    def delete_file(self, object_key: str):
        self.client.delete_object(Bucket=self.bucket, Key=object_key)

    async def adownload_file(self, object_key: str, destination: str):
        await asyncio.to_thread(self.download_file, object_key, destination)

    async def aupload_file(self, file_path: str, object_key: str):
        await asyncio.to_thread(self.upload_file, file_path, object_key)
