# Two private buckets:
#   backups:  nightly database dumps, kept var.backup_days days
#   releases: the deploy files for each version, kept 30 days for rollbacks

locals {
  buckets = {
    backups = {
      expire_days   = var.backup_days
      force_destroy = false # never lose backups to a terraform destroy
    }
    releases = {
      expire_days   = 30
      force_destroy = true
    }
  }
}

resource "aws_s3_bucket" "ops" {
  for_each = local.buckets

  bucket        = "ohq-${each.key}-${local.bucket_suffix}"
  force_destroy = each.value.force_destroy
}

resource "aws_s3_bucket_public_access_block" "ops" {
  for_each = aws_s3_bucket.ops

  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "ops" {
  for_each = aws_s3_bucket.ops

  bucket = each.value.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# The server can write backups but not delete them. Versioning means an overwrite
# keeps the old copy too, so a broken server can't destroy older backups.
resource "aws_s3_bucket_versioning" "ops" {
  for_each = aws_s3_bucket.ops

  bucket = each.value.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "ops" {
  for_each = aws_s3_bucket.ops

  bucket = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "ops" {
  for_each = aws_s3_bucket.ops

  bucket = each.value.id

  rule {
    id     = "expire"
    status = "Enabled"
    filter {}

    expiration {
      days = local.buckets[each.key].expire_days
    }
    noncurrent_version_expiration {
      noncurrent_days = 7
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  depends_on = [aws_s3_bucket_versioning.ops]
}

resource "aws_s3_bucket_policy" "ops" {
  for_each = aws_s3_bucket.ops

  bucket = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "HttpsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [each.value.arn, "${each.value.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.ops]
}
