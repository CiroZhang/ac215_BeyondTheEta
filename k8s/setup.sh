#!/usr/bin/env bash
# One-time setup for the Kubernetes deployment. Safe to run again: each step skips what already exists.
#   k8s/setup.sh infra   -> APIs, the GKE Autopilot cluster, the deployer account (needs Editor on the project)
#   k8s/setup.sh grants  -> GitHub's login to Google and the roles the accounts need (needs Owner: Editor can't
#                           change IAM or create the login pool)
#   k8s/setup.sh github  -> saves the two settings deploy.yml reads as GitHub repository variables (needs gh login)
# After that, every merge into main deploys (.github/workflows/deploy.yml); the first one can be started by hand:
#   gh workflow run Deploy
set -euo pipefail
PROJECT=beyond-the-eta
REGION=us-east4
CLUSTER=beyond-eta
REPO=CiroZhang/ac215_BeyondTheEta
NUM=$(gcloud projects describe $PROJECT --format='value(projectNumber)')
DEPLOYER=github-deployer@$PROJECT.iam.gserviceaccount.com
POOL=projects/$NUM/locations/global/workloadIdentityPools/github

infra() {
  gcloud services enable container.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project $PROJECT
  # Autopilot: Google runs the nodes and bills per pod; Workload Identity and Cloud Storage FUSE are on by default
  gcloud container clusters describe $CLUSTER --region $REGION --project $PROJECT >/dev/null 2>&1 ||
    gcloud container clusters create-auto $CLUSTER --region $REGION --project $PROJECT
  # the account GitHub Actions deploys as
  gcloud iam service-accounts describe $DEPLOYER --project $PROJECT >/dev/null 2>&1 ||
    gcloud iam service-accounts create github-deployer --project $PROJECT --display-name "GitHub Actions deploy to GKE"
}

grants() {
  # GitHub's identity can log in to Google (no key file), but only for runs of this repository
  gcloud iam workload-identity-pools describe github --location global --project $PROJECT >/dev/null 2>&1 ||
    gcloud iam workload-identity-pools create github --location global --project $PROJECT --display-name GitHub
  gcloud iam workload-identity-pools providers describe github --workload-identity-pool github --location global \
      --project $PROJECT >/dev/null 2>&1 ||
    gcloud iam workload-identity-pools providers create-oidc github --workload-identity-pool github --location global \
      --project $PROJECT --issuer-uri https://token.actions.githubusercontent.com \
      --attribute-mapping google.subject=assertion.sub,attribute.repository=assertion.repository \
      --attribute-condition "assertion.repository == '$REPO'"
  # runs of this repository may act as the deployer
  gcloud iam service-accounts add-iam-policy-binding $DEPLOYER --project $PROJECT --role roles/iam.workloadIdentityUser \
    --member "principalSet://iam.googleapis.com/$POOL/attribute.repository/$REPO"
  # the deployer: change objects in the cluster, push images, read which model Cloud Run serves
  gcloud projects add-iam-policy-binding $PROJECT --member serviceAccount:$DEPLOYER --role roles/container.developer \
    --condition None
  gcloud artifacts repositories add-iam-policy-binding beyond-the-eta --location $REGION --project $PROJECT \
    --member serviceAccount:$DEPLOYER --role roles/artifactregistry.writer
  gcloud run services add-iam-policy-binding model --region $REGION --project $PROJECT \
    --member serviceAccount:$DEPLOYER --role roles/run.viewer
  # pods act as the same accounts as on Cloud Run: api -> api-sa (Gemini), model -> model-sa (the bucket)
  for pair in api:api-sa model:model-sa; do
    gcloud iam service-accounts add-iam-policy-binding "${pair##*:}@$PROJECT.iam.gserviceaccount.com" --project $PROJECT \
      --role roles/iam.workloadIdentityUser --member "serviceAccount:$PROJECT.svc.id.goog[beyond-eta/${pair%%:*}]"
  done
}

github() {
  gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo $REPO --body "$POOL/providers/github"
  gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --repo $REPO --body "$DEPLOYER"
}

"${1:?usage: k8s/setup.sh infra|grants|github}"
