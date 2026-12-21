# AWS layout (Assignment 2, Figure 1) as code

Checked with `terraform validate` only. **It has not been applied: no AWS account was used and nothing was created.**

```
terraform -chdir=infra/terraform init -backend=false
terraform -chdir=infra/terraform validate
```

Applying it would need: an AWS account, `acm_certificate_arn`, `alert_email`, images pushed to the ECR repositories,
and the web app build (`infra/web/Dockerfile`). Two differences from the Assignment 2 design: the queue is Redis
(ElastiCache) rather than SQS, and sign-in is the application's own rather than Cognito.
