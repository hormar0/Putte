# AGENTS.md

## Branch and PR rules

- Always branch new work from the latest `main`.
- Always target pull requests at `main` (never `putte-news` and never another `vibe/*` branch).
- Do not push directly to `main`, and do not merge without approval.
- Keep `putte.env`, tokens, and `data/` out of git.

## Pull request rule

Every pull request **targeting `main`** gets a full CodeRabbit review
automatically — configured via `.coderabbit.yaml`
(`reviews.auto_review.enabled: true`). This needs **no GitHub Actions
workflow for CodeRabbit reviews** (that statement is about CodeRabbit reviews
only — it does not cover lint/test CI workflows). When opening a PR by hand
outside CodeRabbit's auto-review, comment `@coderabbitai full review` on it.
