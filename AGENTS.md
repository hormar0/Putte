# AGENTS.md

## Pull request rule

Every pull request **targeting `putte-news`** gets a full CodeRabbit review
automatically — configured via `.coderabbit.yaml`
(`reviews.auto_review.enabled: true` with
`reviews.auto_review.base_branches: ["^putte-news$"]`, because PRs merge into
`putte-news`, not GitHub's default branch `main`). This needs **no GitHub
Actions workflow for CodeRabbit reviews** (that statement is about CodeRabbit
reviews only — it does not cover lint/test CI workflows). When opening a PR by
hand outside CodeRabbit's auto-review, comment `@coderabbitai full review` on it.
