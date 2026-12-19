variable "region" {
  description = "AWS region for everything."
  type        = string
  default     = "us-east-2"
}

variable "domain" {
  description = "The site's name, such as ohq-luc.duckdns.org. Point it at the public_ip output."
  type        = string

  validation {
    condition     = can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.domain))
    error_message = "Use a lowercase host name such as ohq-luc.duckdns.org, without https://."
  }
}

variable "alert_email" {
  description = "Gets budget alerts and Let's Encrypt certificate notices."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "Use an email address."
  }
}

variable "github_subject" {
  description = <<-EOT
    How GitHub names this repository in its sign-in token's "sub" claim, before ":ref:".
    This repository uses immutable subjects, which add the owner's and the repository's
    numeric IDs, so a repository that later takes the same name can't deploy. Read it with:
    gh api repos/OWNER/NAME/actions/oidc/customization/sub (sub_claim_prefix; without
    immutable subjects it's repo:OWNER/NAME).
  EOT
  type        = string
  default     = "repo:Shabbir04@229892317/office-hours-queue@1499903857"
}

variable "create_github_oidc_provider" {
  description = "An AWS account can trust GitHub's sign-in only once. Set false if yours already does."
  type        = bool
  default     = true
}

variable "instance_type" {
  description = "The server's size. t3.small has 2 GB of memory, enough for PostgreSQL, the API and nginx."
  type        = string
  default     = "t3.small"
}

variable "disk_gb" {
  description = "The server's disk. The free plan includes 30 GB of EBS."
  type        = number
  default     = 20
}

variable "backup_days" {
  description = "How many days nightly database backups are kept in S3."
  type        = number
  default     = 30
}

variable "monthly_budget_usd" {
  description = "Alert when the month's usage, before credits, goes over this."
  type        = number
  default     = 25
}

variable "early_warning_budget_usd" {
  description = "Alert when the month's bill after credits, which is real money, goes over this."
  type        = number
  default     = 5
}

variable "early_warning_budget_name" {
  description = "Name of the early-warning budget. If you made it in the console first, use its exact name and import it."
  type        = string
  default     = "ohq-early-warning"
}
