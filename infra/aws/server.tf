# One EC2 server runs everything with Docker Compose: PostgreSQL, the API and the web
# page, behind nginx with a Let's Encrypt certificate. Deploys arrive through SSM.

# Ubuntu 24.04 LTS, as Canonical publishes it.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type          = var.instance_type
  subnet_id              = local.subnet_id
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.app.name
  user_data              = file("${path.module}/user_data.sh")

  # t3 servers start in "unlimited" mode, which bills for CPU bursts past the baseline.
  # Standard mode slows down instead of charging.
  credit_specification {
    cpu_credits = "standard"
  }

  # Only IMDSv2, and only from the server itself, not from inside containers.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = "ohq-app"
  }

  lifecycle {
    # A newer Ubuntu image must not replace the server (and its database).
    # Security updates arrive through unattended-upgrades instead.
    ignore_changes = [ami, user_data]
  }
}

# A fixed public address, so the DuckDNS name keeps working across stops and starts.
resource "aws_eip" "app" {
  domain   = "vpc"
  instance = aws_instance.app.id

  tags = {
    Name = "ohq-app"
  }
}

# ---------- What the server may do in AWS ----------

resource "aws_iam_role" "app" {
  name = "ohq-app-server"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# SSM: deploys arrive as Run Command, and admins get a shell with Session Manager.
resource "aws_iam_role_policy_attachment" "app_ssm" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "app" {
  name = "ohq-app-server"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "WriteAndReadBackups"
        Effect = "Allow"
        # No delete: versioning keeps anything overwritten until the lifecycle rule.
        Action   = ["s3:PutObject", "s3:GetObject"]
        Resource = "${aws_s3_bucket.ops["backups"].arn}/backups/*"
      },
      {
        Sid       = "ListBackups"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.ops["backups"].arn
        Condition = { StringLike = { "s3:prefix" = ["backups/*"] } }
      },
      {
        Sid      = "ReadReleases"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.ops["releases"].arn}/*"
      },
      {
        Sid      = "SignInToEcr"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid      = "PullImages"
        Effect   = "Allow"
        Action   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
        Resource = [for repo in aws_ecr_repository.app : repo.arn]
      },
      {
        Sid    = "ReadSettings"
        Effect = "Allow"
        Action = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
        Resource = [
          "arn:${local.partition}:ssm:${var.region}:${local.account_id}:parameter/ohq",
          "arn:${local.partition}:ssm:${var.region}:${local.account_id}:parameter/ohq/*",
        ]
      },
    ]
  })
}

resource "aws_iam_instance_profile" "app" {
  name = "ohq-app-server"
  role = aws_iam_role.app.name
}
