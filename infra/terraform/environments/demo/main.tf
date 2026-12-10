locals {
  name = "sentinel-${var.environment}"
  tags = {
    Project     = "sentinel"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
  ssm_path = "/sentinel/${var.environment}"

  app_env = merge(
    {
      SENTINEL_DOMAIN                     = var.domain
      ACME_EMAIL                          = var.acme_email
      SENTINEL_REQUIRE_EMAIL_VERIFICATION = tostring(var.require_email_verification)
      SENTINEL_LLM_PROVIDER               = var.llm_provider
      SENTINEL_LLM_MODEL                  = var.llm_model
      SENTINEL_LLM_BASE_URL               = var.llm_base_url
      SENTINEL_SMTP_HOST                  = var.smtp_host
      SENTINEL_SMTP_PORT                  = tostring(var.smtp_port)
      SENTINEL_SMTP_USERNAME              = var.smtp_username
      SENTINEL_SMTP_STARTTLS              = tostring(var.smtp_starttls)
      SENTINEL_SMTP_FROM                  = var.smtp_from
      PROMETHEUS_RETENTION                = var.prometheus_retention
    },
    var.extra_app_env,
  )
}

module "network" {
  source = "../../modules/network"
  name   = local.name
  tags   = local.tags
}

module "secrets" {
  source = "../../modules/secrets"
  prefix = trimprefix(local.ssm_path, "/")
  external_secrets = {
    SENTINEL_LLM_API_KEY   = var.llm_api_key
    SENTINEL_SMTP_PASSWORD = var.smtp_password
  }
  tags = local.tags
}

module "host" {
  source         = "../../modules/host"
  name           = local.name
  vpc_id         = module.network.vpc_id
  subnet_id      = module.network.public_subnet_id
  instance_type  = var.instance_type
  root_volume_gb = var.root_volume_gb
  ingress_cidrs  = var.ingress_cidrs
  ssm_path       = local.ssm_path
  repo_url       = var.repo_url
  git_ref        = var.git_ref
  app_env        = local.app_env
  tags           = local.tags

  # Secrets must exist before the host boots and reads them.
  depends_on = [module.secrets]
}

# Optional DNS record when the domain's hosted zone is in this account.
resource "aws_route53_record" "app" {
  count   = var.route53_zone_id == "" ? 0 : 1
  zone_id = var.route53_zone_id
  name    = var.domain
  type    = "A"
  ttl     = 300
  records = [module.host.public_ip]
}

# Monthly cost guard-rail: e-mails at 80% actual and 100% forecast of the limit.
resource "aws_budgets_budget" "monthly" {
  count        = var.budget_alert_email == "" ? 0 : 1
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:Project$sentinel"]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_alert_email]
  }
}
