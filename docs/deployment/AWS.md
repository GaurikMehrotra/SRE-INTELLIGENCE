# AWS provisioning with Terraform

`infra/terraform/environments/demo` creates a small, self-contained AWS footprint for one SENTINEL host:

| Module | Resources |
|---|---|
| `modules/network` | VPC (`10.40.0.0/16`), one public subnet, internet gateway, route table. The VPC's default security group is locked down (deny all). |
| `modules/secrets` | Random secrets plus a Fernet key, stored as **SSM SecureString** under `/sentinel/<env>/`, plus your optional LLM API key and SMTP password. |
| `modules/host` | Ubuntu 24.04 EC2 instance with IMDSv2 required, an encrypted gp3 root volume, an IAM role limited to SSM core plus reading `/sentinel/<env>/*`, a security group allowing only 80/443 inbound (**no SSH**), an Elastic IP, a CloudWatch auto-recover alarm, and DLM daily snapshots kept for 7 days. |
| environment | Optional Route 53 A record and an optional monthly AWS Budget with e-mail alerts. |

On first boot, the user data (`modules/host/user_data.sh.tftpl`, which contains no secrets):

1. installs Docker, Compose v2 and the AWS CLI;
2. adds swap;
3. clones `repo_url` at `git_ref`;
4. writes `.env.production` (mode 600) from the SSM parameters plus the non-secret settings;
5. runs `scripts/prod-up.sh`.

## Prerequisites

- Terraform 1.9 or later, AWS credentials allowed to manage the resources above, and AWS CLI v2 with the Session
  Manager plugin for shell access.
- A domain you control. With a Route 53 hosted zone in the same account, set `route53_zone_id` and the record
  is created for you. Otherwise, create the A record yourself from the `public_ip` output.
- The repository URL must be cloneable without credentials (public repository or mirror). For a private
  repository, bake a deploy key into a custom AMI or extend the user data.
- **State:** Terraform state contains the generated secrets. Use the commented S3 backend in
  `environments/demo/versions.tf` (encrypted bucket, versioning, DynamoDB lock, restricted access) for anything
  beyond a throw-away demo.
- To scope the budget to this project, activate the `Project` tag as a cost allocation tag (Billing →
  Cost allocation tags). Without that, the budget filter matches nothing.

## Provision

```bash
cd infra/terraform/environments/demo
cp terraform.tfvars.example terraform.tfvars      # edit domain, acme_email, repo_url, git_ref, ...
export TF_VAR_llm_api_key='...'                   # optional, keeps the key out of tfvars
terraform init
terraform plan -out tfplan
terraform apply tfplan
```

Outputs: `public_ip`, `instance_id`, `url`, `ssm_secret_path`.

Bootstrap takes roughly 10–20 minutes, mostly image builds. Follow it with:

```bash
aws ssm start-session --target "$(terraform output -raw instance_id)"
sudo tail -f /var/log/sentinel-bootstrap.log
```

When the log prints `SENTINEL bootstrap finished` and DNS has propagated, open the `url` output. Caddy requests the
certificate on the first HTTPS request, so the A record must already resolve to the Elastic IP.

The demo owner's password is in SSM:

```bash
aws ssm get-parameter --with-decryption --name /sentinel/demo/SENTINEL_DEMO_ADMIN_PASSWORD \
  --query Parameter.Value --output text
```

## Operate

- **Shell:** `aws ssm start-session --target <instance_id>`. The application lives in `/opt/sentinel/app`.
- **Deploy a new version:**

  ```bash
  cd /opt/sentinel/app && sudo git fetch --depth 1 origin <tag-or-branch> && sudo git checkout FETCH_HEAD \
    && sudo scripts/backup-db.sh --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml \
    && sudo scripts/prod-up.sh .env.production
  ```

- **Rotate a secret:** update the SSM parameter, regenerate `.env.production` (rerun the bootstrap's
  `aws ssm get-parameters-by-path …` block or edit the file), then run `scripts/prod-up.sh`. The database
  passwords and `SENTINEL_ENCRYPTION_KEYS` need the extra steps in [OPERATIONS.md](../operations/OPERATIONS.md#rotate-secrets).
- **Grafana, Prometheus, Mailpit:** bound to the host's loopback interface. Reach them with port forwarding:

  ```bash
  aws ssm start-session --target <id> --document-name AWS-StartPortForwardingSession \
    --parameters '{"portNumber":["3001"],"localPortNumber":["3001"]}'
  ```

- **Backups:** DLM snapshots the root volume daily, which holds all Docker volumes. Take an application-consistent
  logical backup with `scripts/backup-db.sh` before upgrades, and copy it off the host (e.g. `aws s3 cp`).

## Changing the instance

`terraform apply` with a new `instance_type` stops and starts the instance in place. The data stays on the root
volume. `user_data` changes do **not** replace the instance (`user_data_replace_on_change = false`), and the AMI
is pinned after creation (`ignore_changes = [ami]`), so a routine `apply` never wipes the host.

## Teardown

```bash
cd infra/terraform/environments/demo
terraform destroy
```

This deletes the instance and its root volume (all application data), the Elastic IP, the VPC, the SSM
parameters, the IAM roles, the alarm and the budget. **DLM-created snapshots are not managed by Terraform and
remain.** Delete them explicitly if you no longer need them:

```bash
aws ec2 describe-snapshots --owner-ids self --filters Name=tag:Backup,Values=sentinel-demo \
  --query 'Snapshots[].SnapshotId' --output text \
  | xargs -n1 aws ec2 delete-snapshot --snapshot-id
```

Also remove the DNS record if you created it manually, and delete the state bucket if it was created only for
this environment.

## Validation status

`terraform fmt -check` passes. `terraform validate` runs in the CI `terraform` job; it was not run locally while
preparing this handover, because the provider registry was not reachable from the build environment. Nothing has
been applied to a real AWS account. Treat the first `plan` and `apply` as the integration test, and check the
plan output before applying.
