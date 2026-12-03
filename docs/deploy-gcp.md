# Deploying to Google Cloud Run (with a staging copy)

This is how the hosted instance runs: two Cloud Run services (web app, figure renderer) per environment, a
PostgreSQL database on [Neon](https://neon.tech) (any PostgreSQL works), and GitHub Actions deploying with
Workload Identity Federation, so no Google key is ever stored in GitHub.

| | staging | production |
|---|---|---|
| Deploys on | every push to `main` | a tag `v1.2.3` (after an approval) |
| Services | `pomodoro-staging`, `pomodoro-figures-staging` | `pomodoro`, `pomodoro-figures` |
| Database | its own (a Neon branch of production is handy) | production |
| Google sign-in | its own OAuth client, or the same client with the staging callback added | |

Staging is where you click through a release before tagging it, and where you point a **test** Claude
connector, so testing never touches real data.

## 1. Project, budget, APIs (once)

```bash
gcloud projects create <project-id>            # or use an existing project
gcloud config set project <project-id>
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
# One image repository per environment, so staging's deploy account can't write production's images:
for env in staging production; do
  gcloud artifacts repositories create pomodoro-$env --repository-format docker --location europe-west1
done
```

Cloud Build is used only by your own first `gcloud run deploy --source` in step 3; GitHub builds the images
itself afterwards.

Link a billing account, then **Billing → Budgets & alerts**: a budget with an alert (and a spending cap if your
account offers one). Pomodoro scales to zero, so a small instance costs little, but set the cap first.

## 2. Secrets (once per environment)

```bash
printf '%s' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" | gcloud secrets create pomodoro-secret-key --data-file=-
printf '%s' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" | gcloud secrets create pomodoro-render-token --data-file=-
printf '%s' 'postgresql://…?sslmode=require'                                     | gcloud secrets create pomodoro-database-url --data-file=-
printf '%s' 'GOCSPX-…'                                                            | gcloud secrets create pomodoro-google-secret --data-file=-
```

Use a `-staging` suffix for the staging copies. Run each service as its **own** service account with no project
roles (the default `…-compute@` account often has Editor on the whole project), and let it read only its own
secrets:

```bash
gcloud iam service-accounts create pomodoro-run --display-name "Pomodoro app (runtime)"
gcloud iam service-accounts create pomodoro-figures-run --display-name "Pomodoro figure renderer (runtime)"
RUN=pomodoro-run@<project-id>.iam.gserviceaccount.com
for s in pomodoro-secret-key pomodoro-database-url pomodoro-google-secret pomodoro-render-token; do
  gcloud secrets add-iam-policy-binding $s --member serviceAccount:$RUN --role roles/secretmanager.secretAccessor
done
gcloud secrets add-iam-policy-binding pomodoro-render-token \
  --member serviceAccount:pomodoro-figures-run@<project-id>.iam.gserviceaccount.com --role roles/secretmanager.secretAccessor
```

Staging gets its own pair (`pomodoro-staging-run`, …) bound only to the `-staging` secrets.

## 3. First deploy by hand (once per environment)

The renderer first, then the app with its settings. Settings stay on the services; later deploys from GitHub
only replace the code.

```bash
REGION=europe-west1
gcloud run deploy pomodoro-figures --source renderer --region $REGION --allow-unauthenticated \
  --service-account pomodoro-figures-run@<project-id>.iam.gserviceaccount.com \
  --set-secrets RENDER_TOKEN=pomodoro-render-token:latest \
  --min-instances 0 --max-instances 3 --memory 1Gi --cpu 1 --concurrency 1 --timeout 60

gcloud run deploy pomodoro --source . --region $REGION --allow-unauthenticated \
  --service-account pomodoro-run@<project-id>.iam.gserviceaccount.com \
  --set-secrets SECRET_KEY=pomodoro-secret-key:latest,DATABASE_URL=pomodoro-database-url:latest,GOOGLE_CLIENT_SECRET=pomodoro-google-secret:latest,FIGURE_RENDERER_TOKEN=pomodoro-render-token:latest \
  --set-env-vars "GOOGLE_CLIENT_ID=….apps.googleusercontent.com,ADMIN_EMAILS=you@example.com,PUBLIC_URL=https://pomodoro.example.com,FIGURE_RENDERER_URL=https://pomodoro-figures-….run.app,PROXY_HOPS=1" \
  --min-instances 0 --max-instances 2 --memory 512Mi --cpu 1 --concurrency 20
```

`--allow-unauthenticated` lets people reach the site; the renderer still answers 401 to anyone without the
token. Set `PUBLIC_URL` to the address people will use: the `…run.app` one, or your domain once it is mapped
(Cloud Run → *Manage custom domains*). The app answers only that host; to keep the `…run.app` address working
next to a domain, add it to `ALLOWED_HOSTS`. When `PUBLIC_URL` changes, Claude users remove and re-add the
connector.

Add `https://<PUBLIC_URL host>/auth/google/callback` to the Google OAuth client ([self-hosting.md](self-hosting.md#google-sign-in)).

## 4. Deploys from GitHub (once)

GitHub Actions deploys with **Workload Identity Federation**: GitHub's short-lived OIDC token is exchanged for
Google credentials, so no key is stored anywhere. Use one deploy account **per environment**, and let only jobs
running in that **GitHub environment** become it. GitHub puts the environment in the token's subject
(`repo:<owner>/<repo>:environment:production`) and runs a `production` job only after its required reviewer
approves, so a workflow that leaves out `environment:`, or a re-pushed tag, gets no production credentials.

```bash
PROJECT=<project-id>; REGION=europe-west1; REPO=<github-user>/pomodoro; NUMBER=$(gcloud projects describe $PROJECT --format 'value(projectNumber)')
gcloud iam workload-identity-pools create github --location global
gcloud iam workload-identity-pools providers create-oidc github --location global --workload-identity-pool github \
  --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition "assertion.repository == '$REPO'"
POOL=projects/$NUMBER/locations/global/workloadIdentityPools/github

deployer () {   # deployer <env> <app service> <renderer service> <runtime account> <renderer runtime account>
  SA=github-deploy-$1@$PROJECT.iam.gserviceaccount.com
  gcloud iam service-accounts create github-deploy-$1 --display-name "GitHub deploys ($1)"
  # Deploy only these two services:
  for svc in $2 $3; do
    gcloud run services add-iam-policy-binding $svc --region $REGION --member serviceAccount:$SA --role roles/run.developer
  done
  # Push images to this environment's repository only (no Cloud Build, no buckets):
  gcloud artifacts repositories add-iam-policy-binding pomodoro-$1 --location $REGION \
    --member serviceAccount:$SA --role roles/artifactregistry.writer
  # Act as these runtime accounts only (not every account in the project):
  for run in $4 $5; do
    gcloud iam service-accounts add-iam-policy-binding $run@$PROJECT.iam.gserviceaccount.com \
      --member serviceAccount:$SA --role roles/iam.serviceAccountUser
  done
  # Only jobs in this GitHub environment of this repository may become this account:
  gcloud iam service-accounts add-iam-policy-binding $SA --role roles/iam.workloadIdentityUser \
    --member "principal://iam.googleapis.com/$POOL/subject/repo:$REPO:environment:$1"
}
deployer staging    pomodoro-staging pomodoro-figures-staging pomodoro-staging-run pomodoro-figures-staging-run
deployer production pomodoro         pomodoro-figures         pomodoro-run         pomodoro-figures-run
gcloud iam workload-identity-pools providers describe github --location global --workload-identity-pool github --format 'value(name)'
```

The deploy accounts get no project-wide roles: two services, one image repository and two runtime accounts each.
What keeps production safe is then on GitHub's side, so set it up before the first tag (below): the
`production` environment's required reviewer and its deployment rule (tags `v*` only).

In GitHub, **Settings → Secrets and variables → Actions → Variables** (these are not secret):

| Variable | Where | Value |
|---|---|---|
| `GCP_PROJECT_ID` | repository | your project id (while it is empty, the Deploy workflow skips itself) |
| `GCP_REGION` | repository | e.g. `europe-west1` |
| `GCP_WIF_PROVIDER` | repository | the provider name printed last above |
| `GCP_DEPLOY_SA` | each environment | `github-deploy-staging@…` / `github-deploy-production@…` |
| `APP_SERVICE`, `RENDERER_SERVICE`, `PUBLIC_URL` | each environment | the services and address of that environment |
| `IMAGE_REPO` | each environment | `europe-west1-docker.pkg.dev/<project-id>/pomodoro-staging` (or `-production`) |

**Settings → Environments:** create `staging` and `production` with those variables. On `production`, add yourself
as a **required reviewer**, turn on *Prevent self-review* if others can push, and under *Deployment branches and
tags* allow only tags `v*`. Add a **tag ruleset** for `v*` that blocks updates and deletions, so a release tag
can't be moved to other code after you approved it. The Google-side bindings above make the environment the
only way to the production account; GitHub's environment rules decide who gets into it.

Then a push to `main` deploys staging, and `git tag v1.0.0 && git push --tags` deploys production after you
approve it. *Actions → Deploy → Run workflow* deploys either by hand (from `main` or a tag only).

## 5. Protect `main` (once)

**Settings → Rules → New branch ruleset** for `main`: require a pull request, require the CI and Security checks,
block force pushes. **Settings → Code security:** turn on secret scanning with push protection, Dependabot alerts
and security updates, and private vulnerability reporting.
