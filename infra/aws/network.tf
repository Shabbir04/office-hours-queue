# The server sits in the account's default VPC, in a public subnet, with a fixed address.

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

locals {
  subnet_id = sort(data.aws_subnets.default.ids)[0]
}

resource "aws_security_group" "web" {
  name        = "ohq-web"
  description = "Office hours queue: only HTTP and HTTPS in. No SSH: use SSM Session Manager."
  vpc_id      = data.aws_vpc.default.id
}

# In: only the web. HTTP stays open for Let's Encrypt and the redirect to HTTPS.
resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each = {
    http-ipv4  = { port = 80, cidr_ipv4 = "0.0.0.0/0", cidr_ipv6 = null }
    https-ipv4 = { port = 443, cidr_ipv4 = "0.0.0.0/0", cidr_ipv6 = null }
    http-ipv6  = { port = 80, cidr_ipv4 = null, cidr_ipv6 = "::/0" }
    https-ipv6 = { port = 443, cidr_ipv4 = null, cidr_ipv6 = "::/0" }
  }

  security_group_id = aws_security_group.web.id
  description       = each.key
  ip_protocol       = "tcp"
  from_port         = each.value.port
  to_port           = each.value.port
  cidr_ipv4         = each.value.cidr_ipv4
  cidr_ipv6         = each.value.cidr_ipv6
}

# Out: HTTPS (AWS APIs, SSM, Docker images, Let's Encrypt), HTTP (Ubuntu's package
# mirrors) and 587 (Gmail). The VPC's own DNS and clock need no rule.
resource "aws_vpc_security_group_egress_rule" "out" {
  for_each = { http = 80, https = 443, smtp-submission = 587 }

  security_group_id = aws_security_group.web.id
  description       = each.key
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
  cidr_ipv4         = "0.0.0.0/0"
}
