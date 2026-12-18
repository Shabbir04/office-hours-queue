# Settings the server reads at each deploy, under /ohq/ in SSM Parameter Store.
# None of these is secret. The Gmail app password is added by hand (see docs/deploy.md),
# so it never passes through Terraform or its state.

locals {
  server_settings = {
    domain            = var.domain
    letsencrypt_email = var.alert_email
    backup_bucket     = aws_s3_bucket.ops["backups"].bucket
    ecr_registry      = local.ecr_registry
  }
}

resource "aws_ssm_parameter" "server" {
  for_each = local.server_settings

  name  = "/ohq/${each.key}"
  type  = "String"
  value = each.value
}
