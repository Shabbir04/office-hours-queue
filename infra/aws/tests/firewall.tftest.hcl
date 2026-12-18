# terraform test, with a fake AWS provider: no account or credentials needed.
# Proves the server's firewall lets in only HTTP and HTTPS, so the metrics ports
# (9464, 9100, 9187), the database and SSH stay closed to the internet.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_subnets" {
    defaults = { ids = ["subnet-0b", "subnet-0a"] }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { insecure_value = "ami-0123456789abcdef0" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  domain      = "ohq-test.duckdns.org"
  alert_email = "alerts@example.com"
}

run "only_the_web_is_open" {
  command = plan

  assert {
    condition     = sort([for rule in aws_vpc_security_group_ingress_rule.web : tostring(rule.from_port)]) == tolist(["443", "443", "80", "80"])
    error_message = "Only ports 80 and 443 may be open to the internet, for IPv4 and IPv6."
  }

  assert {
    condition     = alltrue([for rule in aws_vpc_security_group_ingress_rule.web : rule.from_port == rule.to_port && rule.ip_protocol == "tcp"])
    error_message = "Each ingress rule must open exactly one TCP port, not a range."
  }

  assert {
    condition = alltrue([
      for port in [22, 5432, 8080, 9100, 9187, 9464, 12345] : !anytrue([
        for rule in aws_vpc_security_group_ingress_rule.web : rule.from_port <= port && port <= rule.to_port
      ])
    ])
    error_message = "SSH, the database, the app's own port and the metrics ports must stay closed."
  }

  assert {
    condition     = length(aws_instance.app.vpc_security_group_ids) == 1
    error_message = "The server must use only the web security group."
  }

  assert {
    condition     = sort([for rule in aws_vpc_security_group_egress_rule.out : tostring(rule.from_port)]) == tolist(["443", "587", "80"])
    error_message = "Outbound traffic is limited to HTTP, HTTPS and mail submission."
  }
}
