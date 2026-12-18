# Two budgets, because the free plan's credits hide costs:
#
#   early warning: the bill AFTER credits. Above $5 means real money is being charged,
#                  for something the credits don't cover or because they ran out.
#   monthly:       usage BEFORE credits. The server costs about $21 a month this way,
#                  so going over $25 means something is running that shouldn't be.
#
# Each emails var.alert_email when the month's actual or forecast cost passes it.

locals {
  budgets = {
    early_warning = {
      name           = var.early_warning_budget_name
      limit          = var.early_warning_budget_usd
      include_credit = true
    }
    monthly = {
      name           = "ohq-monthly-usage"
      limit          = var.monthly_budget_usd
      include_credit = false
    }
  }
}

resource "aws_budgets_budget" "cost" {
  for_each = local.budgets

  name         = each.value.name
  budget_type  = "COST"
  limit_amount = format("%.2f", each.value.limit)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_credit = each.value.include_credit
    include_refund = false
  }

  dynamic "notification" {
    for_each = ["ACTUAL", "FORECASTED"]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = 100
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value
      subscriber_email_addresses = [var.alert_email]
    }
  }
}
