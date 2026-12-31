import os
import boto3
from botocore.config import Config
from dotenv import load_dotenv

load_dotenv()

s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["S3_ENDPOINT"],
    region_name=os.environ["S3_REGION"],
    aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
    config=Config(s3={"addressing_style": "path"}),
)

bucket = os.environ["S3_BUCKET"]
local_file = "data/raw/star_comprehensive_wording.pdf"
key = "health/star-health/star_comprehensive_wording.pdf"   # path inside the bucket

s3.upload_file(local_file, bucket, key)
print("Uploaded:", key)

for obj in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
    print(obj["Key"], obj["Size"], "bytes")