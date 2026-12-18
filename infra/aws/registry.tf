# Private image registries. CI pushes an image per commit; the server pulls it.

resource "aws_ecr_repository" "app" {
  for_each = toset(["api", "web"])

  name = "ohq-${each.key}"
  # A tag is a commit. It never moves, so what ran is always known.
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Keep the last 10 images of each: enough to roll back, little enough to stay free.
resource "aws_ecr_lifecycle_policy" "app" {
  for_each = aws_ecr_repository.app

  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 10 images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 10
      }
      action = { type = "expire" }
    }]
  })
}

locals {
  ecr_registry = "${local.account_id}.dkr.ecr.${var.region}.amazonaws.com"
}
