# Syntegra test server: deploy runbook

The test server is at **https://app.engageducation.com** (sign in at `/gate`).
- AWS project: Region **eu-north-1** (Stockholm).
- Server: EC2 `syntegra-test-server`.
- Branch deployed: `feat/private-providers-portal`.

---

## 1. Normal day-to-day: you run nothing

Each push to `feat/private-providers-portal` starts a test run in GitHub Actions. If every test passes, the last job (`deploy-test-server`) updates the server by itself.

To see the result, open https://github.com/ASTEMMIA/ASTEMMIA-syntegra-education-os/actions and pick the latest run. The `deploy-test-server` job should be green. The server takes about 10 to 20 minutes to rebuild after that.

---

## 2. When to run which script

| Situation | Run | Section |
|---|---|---|
| Update the server **now**, without waiting for GitHub Actions | `update-server.sh` | 4 |
| Deploy from a **different branch** (for example after a merge) | `run-everything.sh` with `BRANCH=...` | 5 |
| The repository was **renamed or moved** again | `run-everything.sh` | 3 |
| The deploy role was **deleted**, or this is a **new AWS project** | `run-everything.sh` | 3 |
| GitHub's `deploy-test-server` job fails with `Not authorized to perform sts:AssumeRoleWithWebIdentity` | `run-everything.sh` | 3 |
| Your **IP address changed** and the site won't open | `allow-my-ip.sh` | 6 |

`run-everything.sh` covers everything: it gets the newest code, sets up the deploy role, and updates the server. It is safe to run at any time.

---

## 3. Full set-up or repair: `run-everything.sh`

**Step 1: open AWS CloudShell.**
1. Sign in to the AWS Management Console.
2. Check that the Region at the top right is **Europe (Stockholm) eu-north-1**.
3. Click the CloudShell icon (`>_`) in the top bar and wait for the `~ $` prompt.

**Step 2: go to your copy of the code, or download it the first time.**

```bash
ls ~
```

If the list contains `ASTEMMIA-syntegra-education-os` (or `astemmia-syntegra-education-os`), go into that folder, using the exact name you see:

```bash
cd ~/ASTEMMIA-syntegra-education-os
```

If neither folder is listed, download the code (the repository is public, so no password is needed):

```bash
git clone -b feat/private-providers-portal https://github.com/ASTEMMIA/ASTEMMIA-syntegra-education-os.git ~/ASTEMMIA-syntegra-education-os
```

```bash
cd ~/ASTEMMIA-syntegra-education-os
```

**Step 3: get the newest scripts.** Older copies have a bug that breaks deploys from GitHub.

```bash
git checkout feat/private-providers-portal
```

```bash
git pull
```

**Step 4: run it.**

```bash
bash deploy/aws-free-tier/run-everything.sh
```

It prints four stages, `1/4` to `4/4`, then `all done`. Stage 4 waits while the server rebuilds, which takes about 10 to 20 minutes. Keep the CloudShell tab open.

Stage 3 may print "Not set from here … New repository variable". **You can ignore it.** `AWS_DEPLOY_ROLE_ARN` is already saved in GitHub as a repository secret, and the deploy job reads either a secret or a variable.

**Step 5: check.** Open https://app.engageducation.com/gate and sign in.

---

## 4. Update the server now: `update-server.sh`

This only updates the server. It doesn't touch the deploy role. Do Steps 1 to 3 of section 3 first, then:

```bash
bash deploy/aws-free-tier/update-server.sh
```

It ends with `done: open https://app.engageducation.com/app/ and sign in again`.

---

## 5. Deploy from a different branch

The deploy role trusts **one** branch. To switch branches, do Steps 1 to 3 of section 3, then run the command below, replacing `main` with the branch you want:

```bash
BRANCH=main bash deploy/aws-free-tier/run-everything.sh
```

One more change is needed: the `deploy-test-server` job in `.github/workflows/ci.yml` only runs for `feat/private-providers-portal`, so the workflow must be changed to name the new branch too. Ask Claude to do it.

---

## 6. Your IP address changed: `allow-my-ip.sh`

This script uses Terraform and the file `deploy/aws-free-tier/terraform.tfvars`. That file was never committed (it is git-ignored) and exists only on the computer where the server was first created. Run the script there:

```bash
cd deploy/aws-free-tier
```

```bash
./allow-my-ip.sh
```

To allow only your current address and drop the old ones, run it with `--only`:

```bash
./allow-my-ip.sh --only
```

---

## 7. Troubleshooting

| Message | Meaning and fix |
|---|---|
| `No such file or directory` | You are not inside the code folder. Do Step 2 of section 3. |
| `has local changes; commit or remove them first` | Your copy was edited. Run `git stash`, then run the script again. |
| `the AWS CLI is not signed in` | Use CloudShell, which is signed in automatically, or run `aws configure`. |
| `expected one bucket named syntegra-test-source-...` | The server's storage bucket is missing or duplicated. Ask Claude to look. |
| `expected one running server named syntegra-test-server` | The server is stopped. Start it in EC2 > Instances, then run again. |
| `the update ended with status Failed` | The last 20 lines of the error are shown above the message. Send them to Claude. |
| Sudden `Access Denied` on things that worked before | Check your spend limit in AWS Settings > Billing. |

---

## The scripts

These scripts are in this folder: `run-everything.sh`, `setup-github-deploy.sh`, `update-server.sh`, `bundle.sh`, `allow-my-ip.sh`. Run `git pull` before running any of them.
