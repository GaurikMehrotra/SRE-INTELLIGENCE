# Generates every application secret and stores it as an SSM SecureString under
# /<prefix>/<NAME>. The host reads them at boot; nothing secret is placed in user data.
# NOTE: generated values are also present in Terraform state — keep state in an encrypted,
# access-controlled backend (see docs/deployment/AWS.md).
locals {
  random_secrets = toset([
    "POSTGRES_PASSWORD",
    "SENTINEL_APP_DB_PASSWORD",
    "SENTINEL_JWT_SECRET",
    "SENTINEL_SANDBOX_CONTROLLER_TOKEN",
    "SENTINEL_DEMO_ALERTMANAGER_TOKEN",
    "SENTINEL_DEMO_DEPLOY_TOKEN",
    "SENTINEL_DEMO_ADMIN_PASSWORD",
    "GRAFANA_ADMIN_PASSWORD",
  ])
}

resource "random_password" "this" {
  for_each = local.random_secrets
  length   = each.key == "SENTINEL_JWT_SECRET" ? 64 : 32
  special  = false
}

# Fernet key: 32 random bytes, url-safe base64.
resource "random_bytes" "fernet" {
  length = 32
}

resource "aws_ssm_parameter" "random" {
  for_each = local.random_secrets
  name     = "/${var.prefix}/${each.key}"
  type     = "SecureString"
  value    = random_password.this[each.key].result
  tags     = var.tags
}

resource "aws_ssm_parameter" "encryption_keys" {
  name  = "/${var.prefix}/SENTINEL_ENCRYPTION_KEYS"
  type  = "SecureString"
  value = replace(replace(random_bytes.fernet.base64, "+", "-"), "/", "_")
  tags  = var.tags
}

# Optional externally supplied secrets (LLM key, SMTP password). Empty values are not stored.
resource "aws_ssm_parameter" "external" {
  for_each = nonsensitive(toset([for k, v in var.external_secrets : k if v != ""]))
  name     = "/${var.prefix}/${each.key}"
  type     = "SecureString"
  value    = var.external_secrets[each.key]
  tags     = var.tags
}
