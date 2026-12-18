terraform {
  # 1.10 added use_lockfile: S3 itself locks the state, with no DynamoDB table.
  required_version = ">= 1.10"

  # The bucket comes from infra/bootstrap. Its name and region go in backend.hcl:
  #   terraform init -backend-config=backend.hcl
  backend "s3" {
    key          = "office-hours-queue/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = "office-hours-queue"
      ManagedBy = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  # Bucket names are global, so the account id keeps ours unique.
  bucket_suffix = "${local.account_id}-${var.region}"
}
