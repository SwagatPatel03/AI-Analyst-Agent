#!/bin/sh
set -eu

awslocal s3api create-bucket \
  --bucket finalyst-artifacts \
  --create-bucket-configuration LocationConstraint=ap-south-1 2>/dev/null || true
awslocal s3api put-bucket-versioning \
  --bucket finalyst-artifacts \
  --versioning-configuration Status=Enabled
awslocal sqs create-queue \
  --queue-name finalyst-report-jobs \
  --attributes VisibilityTimeout=900,ReceiveMessageWaitTimeSeconds=20
