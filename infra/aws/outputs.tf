output "public_ip" {
  description = "Point your DuckDNS name here."
  value       = aws_eip.app.public_ip
}

output "instance_id" {
  description = "For a shell on the server: aws ssm start-session --target <this>"
  value       = aws_instance.app.id
}

output "backup_bucket" {
  value = aws_s3_bucket.ops["backups"].bucket
}

output "github_variables" {
  description = "Run these once so the deploy workflow knows where to deploy."
  value       = <<-EOT
    gh variable set AWS_REGION --body "${var.region}"
    gh variable set AWS_DEPLOY_ROLE_ARN --body "${aws_iam_role.deploy.arn}"
    gh variable set ECR_REGISTRY --body "${local.ecr_registry}"
    gh variable set RELEASES_BUCKET --body "${aws_s3_bucket.ops["releases"].bucket}"
    gh variable set INSTANCE_ID --body "${aws_instance.app.id}"
    gh variable set APP_DOMAIN --body "${var.domain}"
  EOT
}
