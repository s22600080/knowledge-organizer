# Security & Privacy

This is a **sanitized** public-candidate copy of the **Digital Self** design docs.

- **No secrets.** Never commit passwords, tokens, cookies, API keys, `.env*`, `service.json`, `*.key`, `*.pem`, `opencode.db*`, credentials. Use environment variables / external secret managers.
- **No personal data.** Excludes raw originals (`1-원본`), personal Evidence/Model/Memory/Simulation (`2-근거`/`3-모델`/`4-기억`/`5-검증`/`7-일일`), `6-설계/03-개인모델`, changelogs, **psychological/cognitive test & clinical & 사주 materials** (originals or derived; TCI·CNS·KWAIS·SCT·eDISC·Big Five; user instruction 2026-12-01: storage-only, not used as basis), conversation originals, real names, birthdates, schools, family, account identifiers, `.obsidian`, separate projects.
- **Originals read-only & separate.** Keep the real vault local/private; do not modify/move/delete raw; external transmission/public upload requires separate approval.
- **Local-first.** See `6-설계/10-보안개인정보.md`, `AGENTS.md` §4/§5/§8/§10, OD-D4. Sensitive-info minimization; masking list to be agreed (`Planned`); external transmission prohibited by default.
- **Vercel.** Only this sanitized output should be deployed. Vercel default is **public**; use Deployment Protection if needed. `.vercelignore` + `.gitignore` are defense-in-depth, **not a guarantee**.
- **Report.** Suspected secret or personal-data exposure: please open a private report / contact the maintainer; do **not** paste secrets in public issues. Recommend running `gitleaks`/`trufflehog` + manual review before any public release. **No 100% guarantee.**

Status: early-stage; not `Operational`/`Tested`; not a substitute for medical/psychological assessment; predictions are not real persons.
