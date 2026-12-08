# research-04-dependency-security-audit

Dependency and supply-chain audit of bark-recon without contacting external services: read package.json, package-lock.json, the SBOM (docs/sbom.md) and docs/dev-dependencies.md. List direct and transitive dependencies, pinned vs floating versions, install scripts, licences that may conflict with the reuse/licence rules in DECISIONS.md, and anything unmaintained or duplicated. Do not run npm audit against the network. Propose follow-up items and flag anything needing an owner decision.

Deliverable: one Markdown report at the path the runner gives you (reports/<date>/research-04-dependency-security-audit.md). No commits, no pushes, no PRs.
