output "bucket_name" {
  value = aws_s3_bucket.uploads.bucket
}

output "bucket_arn" {
  value = aws_s3_bucket.uploads.arn
}

output "bucket_region" {
  value = var.aws_region
}

output "backend_s3_policy_arn" {
  value = aws_iam_policy.backend_s3.arn
}
