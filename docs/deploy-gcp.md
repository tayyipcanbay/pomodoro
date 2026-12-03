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
```

Link a billing account, then **Billing → Budgets & alerts**: a budget with an alert (and a spending cap if your
account offers one). Pomodoro scales to zero, so a small instance costs little, but set the cap first.

## 2. Secrets (once per environment)

```bash
printf '%s' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" | gcloud secrets create pomodoro-secret-key --data-file=-
printf '%s' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" | gcloud secrets create pomodoro-render-token --data-file=-
printf '%s' 'postgresql://…?sslmode=require'                                     | gcloud secrets create pomodoro-database-url --data-file=-
printf '%s' 'GOCSPX-…'                                                            | gcloud secrets create pomodoro-google-secret --data-file=-
```

Use a `-staging` suffix for the staging copies. Give the Cloud Run runtime service account
(`<project-number>-compute@developer.gserviceaccount.com`, or a dedicated one) the **Secret Manager Secret
Accessor** role on these secrets.

## 3. First deploy by hand (once per environment)

The renderer first, then the app with its settings. Settings stay on the services; later deploys from GitHub
only replace the code.

```bash
REGION=europe-west1
gcloud run deploy pomodoro-figures --source renderer --region $REGION --allow-unauthenticated \
  --set-secrets RENDER_TOKEN=pomodoro-render-token:latest \
  --min-instances 0 --max-instances 3 --memory 1Gi --cpu 1 --concurrency 1 --timeout 60

gcloud run deploy pomodoro --source . --region $REGION --allow-unauthenticated \
  --set-secrets SECRET_KEY=pomodoro-secret-key:latest,DATABASE_URL=pomodoro-database-url:latest,GOOGLE_CLIENT_SECRET=pomodoro-google-secret:latest,FIGURE_RENDERER_TOKEN=pomodoro-render-token:latest \
  --set-env-vars "GOOGLE_CLIENT_ID=….apps.googleusercontent.com,ADMIN_EMAILS=you@example.com,PUBLIC_URL=https://pomodoro.example.com,FIGURE_RENDERER_URL=https://pomodoro-figures-….run.app,PROXY_HOPS=1" \
  --min-instances 0 --max-instances 2 --memory 512Mi --cpu 1 --concurrency 20
```

`--allow-unauthenticated` lets people reach the site; the renderer still answers 401 to anyone without the
token. Set `PUBLIC_URL` to the address people will use: the `…run.app` one, or your domain once it is mapped
(Cloud Run → *Manage custom domains*). When `PUBLIC_URL` changes, Claude users remove and re-add the connector.

Add `https://<PUBLIC_URL host>/auth/google/callback` to the Google OAuth client ([self-hosting.md](self-hosting.md#google-sign-in)).

## 4. Deploys from GitHub (once)

Let GitHub Actions deploy as a service account that can only deploy, with no key.

```bash
PROJECT=<project-id>; REPO=<github-user>/pomodoro
gcloud iam service-accounts create github-deploy --display-name "GitHub Actions deploys"
SA=github-deploy@$PROJECT.iam.gserviceaccount.com
for role in roles/run.developer roles/cloudbuild.builds.editor roles/artifactregistry.writer \
            roles/storage.admin roles/iam.serviceAccountUser roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding $PROJECT --member serviceAccount:$SA --role $role
done

gcloud iam workload-identity-pools create github --location global
gcloud iam workload-identity-pools providers create-oidc github --location global --workload-identity-pool github \
  --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
  --attribute-condition "assertion.repository == '$REPO'"
POOL=$(gcloud iam workload-identity-pools describe github --location global --format 'value(name)')
gcloud iam service-accounts add-iam-policy-binding $SA --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/$POOL/attribute.repository/$REPO"
gcloud iam workload-identity-pools providers describe github --location global --workload-identity-pool github --format 'value(name)'
```

The attribute condition means only workflows from your repository can get these credentials; forks can't.

In GitHub, **Settings → Secrets and variables → Actions → Variables** (these are not secret):

| Variable | Value |
|---|---|
| `GCP_PROJECT_ID` | your project id (while it is empty, the Deploy workflow skips itself) |
| `GCP_REGION` | e.g. `europe-west1` |
| `GCP_WIF_PROVIDER` | the provider name printed last above |
| `GCP_DEPLOY_SA` | `github-deploy@<project-id>.iam.gserviceaccount.com` |

**Settings → Environments:** create `staging` and `production`, each with variables `APP_SERVICE`,
`RENDERER_SERVICE` and `PUBLIC_URL`. On `production`, add yourself as a **required reviewer** and allow only tags
`v*` to deploy.

Then a push to `main` deploys staging, and `git tag v1.0.0 && git push --tags` deploys production after you
approve it. *Actions → Deploy → Run workflow* deploys either by hand.

## 5. Protect `main` (once)

**Settings → Rules → New branch ruleset** for `main`: require a pull request, require the CI and Security checks,
block force pushes. **Settings → Code security:** turn on secret scanning with push protection, Dependabot alerts
and security updates, and private vulnerability reporting.
