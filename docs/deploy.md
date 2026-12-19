# Deploying to AWS

The live app runs on one EC2 server, set up by Terraform in [`infra/`](../infra) and updated by GitHub Actions after every merge to `main`.

```
Students and TAs ──HTTPS──▶ your-name.duckdns.org (Elastic IP)
                            EC2 t3.small, Ubuntu 24.04. Ports 80 and 443 only; no SSH.
                            ├─ nginx + Let's Encrypt certificate (renews itself)
                            └─ Docker Compose: web (page, /api proxy) ─▶ api ─▶ PostgreSQL
                                                                              │ nightly pg_dump
                                                                              ▼
                                                                  S3 backups bucket (30 days)

merge to main ─▶ CI passes ─▶ Deploy job, signed in to AWS with GitHub's OIDC token (no stored keys)
                              ├─ builds the api and web images, pushes them to ECR
                              ├─ uploads compose.yaml, deploy/ and scripts/ to the S3 releases bucket
                              └─ SSM Run Command on the server: deploy/install.sh <commit>
                                   backup ─▶ pull ─▶ up --wait ─▶ nginx/HTTPS ─▶ check /health shows <commit>
```

## What it costs

Before credits, in us-east-2. The free plan's credits pay for it.

| Item | Per month |
|---|---|
| t3.small server (`cpu_credits = "standard"`, so no burst charges) | about $15.20 |
| Public IPv4 address | about $3.65 |
| 20 GB gp3 disk | about $1.60 |
| S3, ECR, SSM Parameter Store, data out | cents |
| **Total** | **about $20.50** |

**Paused** (the server stopped, see [Day to day](#day-to-day)), it costs about $5.30 a month: the IP address and the disk.

On $119.98 of credits that's about 5.8 months, longer than is left on the free plan, which ends May 19, 2027. Terraform sets two budgets that email you:

- **Early warning, $5, after credits:** any real money being charged, for something the credits don't cover or because they ran out.
- **Monthly usage, $25, before credits:** something is running that shouldn't be.

## One-time setup

These steps are yours: they need your AWS sign-in, a DuckDNS account and a Google app password. Nothing here has been run against the real account yet.

1. **Install** Terraform 1.10 or newer and AWS CLI v2. Sign the CLI in as an admin user (not the root user): `aws configure sso`, or `aws configure` with that user's access key.

2. **Make the state bucket.** Terraform keeps its state in a private, versioned S3 bucket:

   ```bash
   cd infra/bootstrap
   terraform init
   terraform apply
   terraform output -raw backend_config > ../aws/backend.hcl
   ```

3. **Pick a name** at [duckdns.org](https://www.duckdns.org): sign in and add a subdomain, such as `ohq-luc`.

4. **Fill in your settings:**

   ```bash
   cd ../aws
   cp terraform.tfvars.example terraform.tfvars   # set domain and alert_email
   ```

5. **If you already made the $5 budget in the AWS console**, bring it under Terraform instead of making a second one. Set `early_warning_budget_name` in `terraform.tfvars` to its exact name, then:

   ```bash
   terraform init -backend-config=backend.hcl
   terraform import 'aws_budgets_budget.cost["early_warning"]' "$(aws sts get-caller-identity --query Account --output text):THE BUDGET NAME"
   ```

6. **Create everything:**

   ```bash
   terraform init -backend-config=backend.hcl
   terraform plan    # read it: about 40 resources, nothing destroyed
   terraform apply
   ```

   If `apply` says the GitHub OIDC provider already exists, set `create_github_oidc_provider = false` and apply again.

   The deploy role trusts only this repository's `main` branch, by the name GitHub gives it in its sign-in token (`github_subject`). This repository uses GitHub's immutable subjects, which add the owner's and the repository's numeric IDs. For a fork or a new repository, read yours with `gh api repos/OWNER/NAME/actions/oidc/customization/sub` and set `github_subject` to its `sub_claim_prefix`, or to `repo:OWNER/NAME` if immutable subjects are off. If it's wrong, the deploy fails with "Not authorized to perform sts:AssumeRoleWithWebIdentity".

7. **Point DuckDNS at the server:** paste `terraform output -raw public_ip` into your subdomain's IP field on duckdns.org and click **update ip**. Check that it took, since the page doesn't always save it:

   ```bash
   dig +short your-name.duckdns.org @ns1.duckdns.org
   ```

   If that still shows the old address, open this in your browser with your own token from the DuckDNS page. It answers `OK` when the address is saved. Don't paste the token anywhere else: anyone with it can point your name somewhere else.

   ```
   https://www.duckdns.org/update?domains=your-name&token=YOUR-TOKEN&ip=PUBLIC-IP
   ```

8. **Gmail, for sign-in emails.** Make an [app password](https://myaccount.google.com/apppasswords) for the Gmail account the app sends from. Then store it in SSM Parameter Store, where only the server can read it. The `read` prompt keeps it out of your shell history, and works in both zsh (the Mac's shell) and bash:

   ```bash
   aws ssm put-parameter --name /ohq/smtp_username --type String --value you@gmail.com
   printf 'App password: '; read -rs pw; echo; aws ssm put-parameter --name /ohq/smtp_password --type SecureString --value "$pw"; unset pw
   aws ssm put-parameter --name /ohq/mail_from --type String --value "Office Hours Queue <you@gmail.com>"
   ```

   Until you do this, the app still runs, but sign-in links go to the API's log instead of email.

   The server reads these when it's deployed, so if the app is already running, deploy again afterwards: `gh workflow run deploy.yml --ref main`.

9. **Tell GitHub where to deploy.** From the repository folder, with `gh` signed in:

   ```bash
   terraform -chdir=infra/aws output -raw github_variables | sh
   ```

10. **Deploy:** run `gh workflow run deploy.yml --ref main`, or merge anything to `main`. Watch it in the Actions tab. The first deploy also gets the HTTPS certificate, so DuckDNS must already point at the server. Then open `https://your-name.duckdns.org`.

11. **Test a restore once.** Start a shell on the server (this needs the [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)), take a backup, and restore it into a scratch database:

    ```bash
    aws ssm start-session --target "$(terraform -chdir=infra/aws output -raw instance_id)"
    sudo systemctl start ohq-backup.service
    sudo bash -c 'set -a; . /opt/ohq/backup.env; /opt/ohq/current/scripts/restore.sh check latest'
    ```

    It prints each table's row count in the backup next to the live database. Write the date and the result under [Restore drills](#restore-drills).

## Day to day

| To | Do |
|---|---|
| Deploy | Merge to `main`. CI runs, then the Deploy job. |
| Roll back | Actions → Deploy → Run workflow, with the older commit's full SHA as `version`. The last 10 images and 30 days of deploy files are kept. |
| Get a shell | `aws ssm start-session --target <instance_id>`. There's no SSH: port 22 is closed. |
| Read logs | `sudo docker logs --tail 100 office-hours-queue-api-1` (or `-web-1`, `-db-1`) |
| See backups | `aws s3 ls s3://<backup_bucket>/backups/` |
| Back up now | `sudo systemctl start ohq-backup.service` |
| Usage numbers (students served, sessions, waits) | `sudo docker exec -i office-hours-queue-db-1 sh -c 'psql -U "$POSTGRES_USER" -d office_hours' < /opt/ohq/current/scripts/usage-report.sql` |
| Check the certificate renews | `sudo certbot renew --dry-run` |
| Pause the server (site offline, data kept) | `aws ec2 stop-instances --instance-ids <instance_id>`. While it's stopped the Deploy job fails, so start it again before merging to `main`. |
| Start it again | `aws ec2 start-instances --instance-ids <instance_id>`. The site answers again within about two minutes, at the same IP address, with the same data. |

**Restore over the live database** (after data loss), on the server:

```bash
sudo bash -c 'set -a; . /opt/ohq/backup.env; /opt/ohq/current/scripts/restore.sh replace latest'
```

It backs up the current database first, stops the API, restores, and starts the API again. It asks you to type the database's name before it changes anything.

**If the server is lost:** run `terraform apply -replace=aws_instance.app` (the Elastic IP, and so DuckDNS, stays the same). Then run the Deploy workflow, and `restore.sh replace latest` as above.

## Monitoring

Metrics, dashboards and alerts are in [monitoring.md](monitoring.md). They start on the next deploy after you add the Grafana Cloud settings to SSM.

## Security

- Only ports 80 and 443 are open. Admin access goes through SSM Session Manager, which AWS logs.
- The server only makes outbound connections on 80, 443 and 587 (Gmail). It requires IMDSv2, and containers can't reach the metadata service.
- GitHub can deploy only from `main`. AWS trusts GitHub's short-lived OIDC token for this repository's main branch alone, and no AWS key is stored in GitHub.
- The server can write backups but not delete them. The bucket is versioned, so an overwritten backup is kept too.
- The Gmail app password is a SecureString in SSM. It never passes through Terraform or Git. The database password is made on the server at the first deploy and stays in `/opt/ohq/.env` (root only).
- Every bucket blocks public access, refuses plain HTTP and is encrypted. Terraform's state bucket is versioned.

## How the deploy is tested

The real `apply` needs your AWS account, so CI checks everything short of it on every pull request:

- `terraform fmt`, `terraform validate`, and tflint with the AWS rules
- shellcheck on every script
- `deploy/test-install.sh` runs `install.sh` twice (a first deploy, then a redeploy) in Ubuntu 24.04 with its real nginx. AWS, Docker and certbot are faked and record their calls. Six deliberate mistakes were tried, and each one fails it.
- The Docker job:
  - backs up the database, restores the backup into a scratch database, then restores it over the live one, and runs the smoke test
  - runs the Playwright tests again through `deploy/nginx-https.conf` on nginx 1.24, with HTTPS, Secure cookies and WebSockets
  - checks that config's limit on sign-in links per client: 30 at once get through, then 429 with the JSON message the page shows, and other requests aren't limited (`deploy/test-sign-in-limit.sh`)
- The production Compose file loads.

## Restore drills

| Date | Backup | Result |
|---|---|---|
| Dec 18, 2026 | `office_hours-20261219T030323Z-nightly.dump` (22 KB), taken by hand through SSM | Restored into a scratch database at migration 0002. All 8 tables matched the live row counts, and the scratch database was dropped |
