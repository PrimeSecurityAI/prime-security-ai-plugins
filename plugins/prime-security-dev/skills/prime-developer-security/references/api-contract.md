# Developer tools contract

All tools are on the Prime MCP server and act as the signed-in user. The plugin hooks call the same security context routes (`POST /dev/security-context`, `/dev/security-context/{context_id}/files`) with a PAT.

| Feature | Tool | Arguments | Returns |
|---|---|---|---|
| Security context | `get_developer_security_map` | `organization`, `repository`, `platform` | Security map |
| | `get_developer_security_files` | `context_id`, `paths` (1–10), query `limit` (≤5 per kind) and `offset` (non-zero needs exactly one path) | File cards |
| | `get_developer_security_details` | `context_id`, `issue_ids`, `safeguard_ids`, `component_ids` (≤10 each), `guardrail_categories` (≤5), `limit`, `offset` (page design attack vectors or guardrail rules, one per request) | Full text |
| | `report_developer_security_context_outcome` | `context_id`, `feedback[] {kind, id (string), helpful, reason?}` (≤50, delivered items only), `issue_ids` (≤20, confirmed fixed); at least one of them; call per item as it helps, a later report for an item replaces the earlier one | Recorded outcome |
| Security plan | `create_developer_security_plan` | `code_references`, `title`, `markdown`, `context_id?` | Plan with `id`, `security_review_id` |
| | `get_developer_security_plan` | `plan_id` | Plan with `security_review` |
| PR security review | `start_developer_pr_review` | `pr_ref`, `context_id?` | `job`, `review` |
| | `get_developer_pr_review` | `review_id` | PR review |

## Inputs

`platform` is `github`, `gitlab`, `bitbucket` or `upload`. `paths` are files or directories relative to the repository root.

`CodeFileRef`: `{organization, repository, platform, branch?, commit?, pull_request?, filename?}`. At most one revision field; none means the default branch. `filename` is a relative file or directory; none means the whole repository. A request holds 1–100 references, all for the same repository and revision.

`pr_ref`: `{organization, repository, platform, pull_request}`.

## Outputs

Every security context response carries `unavailable_sources`, and `truncated_sources` (more items exist than returned). All data is stored analysis; uncommitted code and current fixes are not verified.

- Security map: `context_id`, `connected` (false when the repository is not connected to Prime: no stored code findings; guardrails still apply), `advanced` (false: base developer security, guardrails only; empty `issue_counts` and `hotspots`, no file cards), `issue_counts {severity: count}` of open code issues, `hotspots[] {path, findings_count}`, `guardrails[] {category, total, titles[]}`.
- File cards: `cards[]` with `path`, and for each kind a page `{results[], size, limit, offset, total, has_next}` whose `results` are:
  - `issues[]`: `{id, title, type, severity, locations[], suggested_fix}`
  - `safeguards[]`: `{id, title, assessment, locations[]}`
  - `components[]`: `{external_id, name, role, security_controls[]}`
  - `design_attack_vectors[]`: `{id, name, component_id}`

  Paths without stored findings are omitted.
- Details: `issues[]` (adds `description`, `steps`, `recommendations`), `safeguards[]` (all `locations`, `analysis_markdown`, `recommendations`), `components[]` (`description`, `security_controls[] {id, name, implementation_status, details}`), `design_attack_vectors[]` of the requested components (`component_id`, `description`, `steps`, `security_review_title`), `guardrails` (a page of full rules of the requested categories). Ids that are unknown or outside the repository are omitted.
- `security_review`: `processing_status` `{job_status, design_doc_status, processing_progress_percent}`, `risk_score`, `summary`, `top_recommendations`, `policy_recommendations`, `attack_scenarios`, `stride_threats`, `linddun_threats`.
- PR review: `id`, `review_state` (`PENDING`, `PROCESSING`, `WAITING_FOR_CATALOG`, `COMPLETED`, `FAILED`, `CANCELED`), `guardrail_issues`, `threat_issues`, `sca_issues`, `secret_issues`.

## Errors

| Error | Meaning |
|---|---|
| 401 | MCP login expired or missing; log in again ([setup](setup.md)). |
| 403 `E2107-DeveloperSecurityNotEnabled` | Developer security is off for the account. |
| 409 `developer_feature_disabled` | An account admin turned developer guardrails off (every developer tool is refused), or the account is base (guardrails only): files, details other than `guardrail_categories`, outcomes with `issue_ids`, plan reviews and PR reviews are refused. |
