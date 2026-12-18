# terraform-linters/tflint: catches mistakes terraform validate doesn't, such as an
# instance type that doesn't exist. Run from infra/: tflint --init && tflint --recursive
plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "aws" {
  enabled = true
  version = "0.50.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}
