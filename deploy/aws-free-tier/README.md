# Free-tier test server (AWS, eu-north-1)

One small EC2 server that runs the whole of Syntegra Education with Docker Compose, filled with
demonstration data, at **https://app.engageducation.com** behind a site password. It is for
trying the platform and showing it to people. It is not a pilot or production environment.

**Demonstration data only.** The server runs in dev mode: the sign-in asks for a login name and
nothing else, and the encryption keys are the public development keys in the repository. Never
enter real learner, parent or staff details. Production follows CEDA §15 (RDS Multi-AZ, ECS/EKS,
`deploy/terraform/records`) instead.

## What runs

| Part | Where |
|---|---|
| EC2 `t3.small` (2 GB, Ubuntu 24.04), 30 GB encrypted gp3 disk, 2 GB swap | default VPC, eu-north-1 |
| MySQL 9.7.4, the app (API + all screens), the notify, Daybook, records and email workers | Docker Compose, `server/compose.yml` |
| Caddy: HTTPS from Let's Encrypt, the site password, then the app | `server/Caddyfile.template` |
| A fixed public address (Elastic IP), so the name and certificate survive stop/start | |
| An S3 bucket holding the source bundle (the repository at one commit) | private, TLS only |
| A monthly budget that emails you at 80% spent and when the forecast passes 100% | |
| Optional: the domain's DNS in Route 53, with the site's record (section "DNS") | |

Access: HTTPS (443) only from the addresses in `allowed_cidrs`. Port 80 is open so Let's Encrypt
can issue the certificate; it only redirects to HTTPS. There is no SSH; you reach the server
through Session Manager. The server's role can read the source bundle and nothing else, and the
containers cannot use it (IMDSv2, hop limit 1).

What dev mode means on screen: email and texts are written to the worker logs, not sent;
payments go through the built-in test gateway; OCR reads the text layer of PDFs (Amazon
Textract is not offered in eu-north-1); search uses MySQL full-text ranking.

## Cost

eu-north-1 on-demand prices (AWS Price List, December 2026), paid from your free-plan credits
(100 USD, until 12 June 2027):

| | per hour | per month, running all the time |
|---|---|---|
| t3.small | 0.0216 USD | about 15.80 USD |
| 30 GB gp3 disk | | about 2.50 USD |
| public IPv4 address | 0.005 USD | about 3.65 USD |
| Route 53 hosted zone, if `dns_zone` is set | | 0.50 USD |
| **Total** | | **about 22.50 USD**: the credits last about 4½ months |

Stopped, only the disk and the address are charged: about 6 USD a month. `m7i-flex.large`
(8 GB) is also on the free plan, at about 80 USD a month in total. The T3 server is set to
"standard" CPU credits, so it slows down instead of charging extra under heavy load.

## Before you start

- The AWS CLI signed in to the project (`aws login`) with the `default` profile.
- Terraform 1.9 or later, and git.
- For the progress log (step 6): the
  [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html).
- Access to the domain at its registrar, Squarespace Domains (to change its nameservers once).

## Deploy

1. **Settings.** In this folder:

   ```bash
   cp example.tfvars terraform.tfvars
   ```

   Edit `terraform.tfvars`: put your address (from https://checkip.amazonaws.com) followed by
   `/32` in `allowed_cidrs`, one line per tester; and your email in `alert_email`. Check the DNS
   lines against the section "DNS" below. Git ignores this file.

2. **Source bundle.** Commit what you want on the server, then:

   ```bash
   ./bundle.sh
   ```

3. **Credentials for Terraform.** Terraform cannot read the `aws login` sign-in directly, so
   hand it the current session (it lasts as long as the sign-in, at most 12 hours):

   ```bash
   eval "$(aws configure export-credentials --profile default --format env)"
   ```

4. **Create it.** Terraform keeps its state in an S3 bucket of the project (section "State");
   make that bucket once, then:

   ```bash
   cp backend.example.hcl backend.hcl   # put in the bucket's name
   terraform init -backend-config=backend.hcl
   terraform apply
   ```

5. **Point the name at the server**, as the section "DNS" below describes. Until
   `app.engageducation.com` points at the server, Caddy cannot get the certificate; it keeps
   trying and succeeds within minutes of the change.

6. **Wait about 20–25 minutes** while the server builds the app image and loads the
   demonstration data. To watch:

   ```bash
   aws ssm start-session --target "$(terraform output -raw instance_id)"
   ```

   Then, in that session:

   ```bash
   sudo tail -f /var/log/syntegra-setup.log
   ```

   It ends with `== ready: https://app.engageducation.com/app/`.

7. **Open it.** Go to `https://app.engageducation.com/`. The browser asks for the site password
   once (user `syntegra`):

   ```bash
   terraform output -raw site_password
   ```

   Then sign in with an organisation code and a login name:

   | Organisation code | Login | Who |
   |---|---|---|
   | `SYNTEGRA` | `admin@example.org` | platform administrator |
   | `NG-AB` | `admin@abia.example` | Abia State officer: monitoring dashboard, the example schools |
   | `NG-ARMY` | `army.admin@example.org` | Army education administrator: the Army estate, the Depot school |
   | `NG-AB` | `head@abia.example` | head of the Abia demonstration school with the most classes: attendance, repair reports |
   | `NG-AB` | `works@abia.example` | works and maintenance officer: repair reports with video, schedules and finishes repairs |
   | `NG-AB` | `inspector@abia.example` | school inspector: inspections with video evidence |
   | `NG-AB` | `certificates@abia.example` | certificate authority: past students' reissue applications to review |
   | `NG-AB` | `education.admin@abia.example` | education administrator over that school's LGEA: staff access for its schools |
   | `NG-AB` | `bursar@abia.example` | bursar of the head's school (EXAMPLE Girls Secondary School): fees, spending, bank reconciliation |
   | `NG-AB` | `teacher.primary@abia.example` | Primary 4A class teacher at EXAMPLE Model Primary School: Mathematics and English, assignments |
   | `NG-AB` | `teacher.secondary@abia.example` | Mathematics teacher (JSS 2A and JSS 1A) at EXAMPLE Girls Secondary School |
   | `NG-AB` | `lecturer@abia.example` | lecturer at EXAMPLE State University: 100 Level Computer Science courses |
   | `NG-ARMY` | `bursar.depot@army.example`, `head.depot@army.example` | bursar and head of the Depot Nigerian Army Nursery and Primary School, Osogbo |
   | `NG-ARMY` | `head@army.example`, `bursar@army.example`, `works@army.example`, `inspector@army.example`, `certificates@army.example`, `education.admin@army.example` | the same, in the Army |

## DNS

`engageducation.com` is registered at **Squarespace Domains** (until 15 October 2027), but its
DNS is answered by **DigitalOcean** (`ns1–3.digitalocean.com`). On 12 December 2026 the bare
domain, `www` and `app` all pointed at the DigitalOcean server 134.209.246.54, and there were
no email (MX) or text (TXT) records.

**When the DigitalOcean account or its domain entry is deleted, the whole domain stops
resolving**: `app`, `www` and the bare name all fail, even with the AWS server running. The
registration at Squarespace is unaffected. So move the DNS before DigitalOcean goes. There are
two ways:

**A. Route 53 (the settings in `example.tfvars`).** With `dns_zone = "engageducation.com"`,
Terraform creates the domain's zone in Route 53 with the `app` record pointing at the server,
plus the records in `dns_records_kept` (the bare domain and `www`, still pointing at
DigitalOcean so the current site keeps working). Then:

1. Before switching, compare the zone with DigitalOcean's (Networking → Domains →
   engageducation.com). Add any record that is missing, other than DigitalOcean's own NS and
   SOA records, to `dns_records_kept` (A records), or ask for other types to be added to
   `main.tf`. Apply again.
2. Print the four Route 53 nameservers:

   ```bash
   terraform output dns_nameservers
   ```

3. At Squarespace (Domains → engageducation.com → DNS → Nameservers), choose custom
   nameservers and enter those four in place of DigitalOcean's.
4. Within a few hours (up to 48), the internet asks Route 53. Check:

   ```bash
   dig NS engageducation.com +short
   ```

   ```bash
   dig app.engageducation.com +short
   ```

5. When the DigitalOcean server is shut down, delete its entries from `dns_records_kept`, or
   point them at the new site, and apply. The DigitalOcean account can then close without
   affecting the domain.

`terraform destroy` would also delete the zone. Before destroying, either move the
nameservers elsewhere or remove the zone from Terraform's care with
`terraform state rm aws_route53_zone.domain aws_route53_record.kept` (then delete the zone in
the console when no longer needed).

**B. Keep DNS where it is for now.** Set `dns_zone = ""` and, after applying, create the
record from `terraform output dns_record` at DigitalOcean: change the A record for `app` to the
`site_address` output. Before DigitalOcean closes, move the DNS anyway: to Route 53 (way A) or
to Squarespace's own DNS (Squarespace: Domains → DNS → "Use Squarespace nameservers"), copying
every record across first.

## State

Terraform's record of what it made, including the site password, is kept in a private,
encrypted, versioned S3 bucket of the project (`syntegra-test-tfstate-<account id>`), not on
the computer that ran it. Any computer signed in to the project can then update or remove the
server:

```bash
eval "$(aws configure export-credentials --profile default --format env)"
terraform init -backend-config=backend.hcl
terraform output -raw site_password
```

To make the bucket the first time:

```bash
B=syntegra-test-tfstate-$(aws sts get-caller-identity --query Account --output text)
aws s3api create-bucket --bucket "$B" --region eu-north-1 \
  --create-bucket-configuration LocationConstraint=eu-north-1
aws s3api put-public-access-block --bucket "$B" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$B" --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "$B" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
```

`terraform destroy` leaves this bucket; delete it by hand when you no longer need it.

## Deploy from CI

Once set up, every push to `feat/private-providers-portal` whose CI is green updates this server
by itself: the CI job `deploy-test-server` uploads that commit's source bundle and runs
`syntegra-update` on the server, then fails the run if the update fails. Set it up once:

1. With the AWS CLI signed in to the project (CloudShell works): `bash setup-github-deploy.sh`.
   It creates GitHub's OIDC identity provider (if the account has none) and the role
   `syntegra-test-github-deploy`, which only this repository's CI on this branch can assume and
   which may only upload the bundle, find the server and run `syntegra-update` on it. No access
   key is created.
2. In GitHub: Settings, Secrets and variables, Actions: add `AWS_DEPLOY_ROLE_ARN` with the role's
   ARN the script prints, as a variable or a secret (either works). Without it the job deploys
   nothing.

The server's site password, database passwords and signing key stay on the server; CI never sees
them.

## Update to a newer commit

**Everything in one go:** `bash run-everything.sh`. It gets the newest code, does the one-time
set-up for deploys from CI (safe to repeat), sets or tells you the GitHub variable
`AWS_DEPLOY_ROLE_ARN`, then updates the server and waits for the result.

The simplest way, from any computer (or AWS CloudShell) signed in to the project, with no
Terraform: `bash update-server.sh`. It pulls the branch, packs it, uploads it to the source
bucket, tells the server to run `syntegra-update` and waits for the result. With Terraform:

```bash
./bundle.sh
eval "$(aws configure export-credentials --profile default --format env)"
terraform apply
aws ssm send-command --instance-ids "$(terraform output -raw instance_id)" \
  --document-name AWS-RunShellScript --parameters commands=/usr/local/sbin/syntegra-update
```

The `terraform apply` uploads the new bundle. The `aws ssm send-command` makes the server fetch
it, rebuild and restart; migrations run on start. The data stays, and the demonstration data is
not loaded twice.

The demonstration registers stay current. Each update, and every weekday at 06:40 Lagos time
(timer `syntegra-demo-attendance`), adds the registers and staff days that are missing from the
last 30 school days. This covers every demonstration school: Abia (NG-AB), the private schools
and the Army (NG-ARMY). Registers already taken are left alone. To run it by hand:
`docker compose -p syntegra exec -T api python -m syntegra.cli demo-attendance`.

## Real email through Gmail

In dev mode the server only notes each email's subject in its log, so nobody receives sign-up
links or sign-in codes (the providers portal needs both). For testing, the server can send real
email through an SMTP account, such as a Gmail account. Production uses Amazon SES (ADR-017).

1. **A Gmail app password.** In the Gmail account: turn on 2-Step Verification, then create an
   app password at https://myaccount.google.com/apppasswords (16 letters). Gmail sends at most
   about 500 emails a day, and new senders can land in spam at first.
2. **Put it on the server, nowhere else.** In the AWS console: EC2, Instances, the server,
   **Connect**, **Session Manager**, **Connect**. In the browser terminal (your Gmail address in
   both places, the app password without spaces):

   ```bash
   sudo tee /opt/syntegra/email.env > /dev/null <<'EOF'
   EMAIL_SENDER=smtp
   EMAIL_FROM=yourname@gmail.com
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USERNAME=yourname@gmail.com
   SMTP_PASSWORD=abcdefghijklmnop
   EOF
   sudo chmod 600 /opt/syntegra/email.env
   sudo /usr/local/sbin/syntegra-update
   ```

   The update restarts the app with email on (the server must already run a commit with SMTP
   support; see "Update to a newer commit"). To go back to the log only, delete the file and run
   `sudo /usr/local/sbin/syntegra-update` again.

## Pause and resume

```bash
aws ec2 stop-instances --instance-ids "$(terraform output -raw instance_id)"
```

```bash
aws ec2 start-instances --instance-ids "$(terraform output -raw instance_id)"
```

The stack starts by itself after a start, at the same address.

## Remove everything

```bash
terraform destroy
```

This deletes the server, its disk and data, the address, the bucket, the budget and, when
`dns_zone` is set, the DNS zone: read the end of the section "DNS" first.

## When something is wrong

| Symptom | Look at |
|---|---|
| The page never loads | Is your address in `allowed_cidrs`? Your address changes on mobile data and most home broadband: run `./allow-my-ip.sh` (adds today's address and applies only the firewall rules; `--only` drops the old ones). Does `dig app.engageducation.com +short` give `site_address`? |
| Certificate warning | DNS not yet pointing at `site_address`; Caddy retries: `sudo docker compose -p syntegra logs caddy` |
| Setup stopped | `/var/log/syntegra-setup.log`; run `sudo /usr/local/sbin/syntegra-update` to try again |
| `429 Too Many Requests` pulling images | Docker Hub's limit for anonymous pulls; wait an hour and run `syntegra-update` again |
| Signed out again and again after signing in | Before 15 December 2026 each web worker signed sign-in tokens with its own random key, so a token from one worker was refused by the other. `setup.sh` now makes one key (`/opt/syntegra/token-key.pem`, readable only by the app) for every worker: run `sudo /usr/local/sbin/syntegra-update`, then sign in again |
| The CI job `deploy-test-server` fails | Its log shows the update's last lines; on the server, `/var/log/syntegra-setup.log`. "Not authorized to perform sts:AssumeRoleWithWebIdentity": run `setup-github-deploy.sh` again and check `AWS_DEPLOY_ROLE_ARN` |
| Emails (such as parent sign-in codes) | `sudo docker compose -p syntegra logs send-email` |
| Budget email | Stop the server, or `terraform destroy` |
