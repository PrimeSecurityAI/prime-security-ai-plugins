# Prime Security Dev release checklist

Proposed unpublished version: **1.5.0-alpha.13**. Record the immutable commit, client/model versions, OS and API origin with results. Operator behavior and version stay unchanged.

## What changed in alpha.13

One agent session is one Prime session across repositories. `POST /dev/security-context` replaces the map and files routes: the hooks resolve each file's repository from its own git root and `origin` remote, send the paths grouped by repository (up to 5 repositories and 10 paths per call) with the session's `context_id`, `client_key` (SHA-256 of the agent session id, so a lost state file or resume finds the same session) and `deadline_ms`, and render the result per file. Session start sends the working directory only inside a git repository and no longer resets the session on resume or compaction. Base accounts get the same flow with guardrails only. The skill uses `get_developer_security_context` instead of `get_developer_security_map` and `get_developer_security_files`, and plan reviews may span repositories.

Edits and pushes are read from git, not from the client's edit tools: on every file or shell hook call (Claude Code `Bash`, Codex `Bash`, Copilot `bash`, Cursor `Shell`), the hooks run read-only `git --no-optional-locks status` and the `refs/remotes/origin/<branch>` reflog in the working directory's repository only, with a one-second git budget; in other repositories they run only `rev-parse` and `remote get-url`, which execute no repository config. Files changed there since the session started count as edits however they were made, including by hand (paths only). On advanced accounts a file's first edit sends its context again, even after a read, and the main agent (not subagents) additionally gets one line to fix issues in changed lines (asking about others), one offer of a plan review on the session's first edit, and, after the session pushes the working directory's branch to `origin`, a reminder to settle Prime issues and offer a PR review. Nothing is blocked.

## What changed in alpha.7 and alpha.8

The hooks make one `POST /dev/security-context` call per session and pick the mode from it: a 403 `E2107-DeveloperSecurityNotEnabled` gives a one-time "contact your account team or Prime admin" notice (MCP-only clients get the same message in the server instructions); a 409 (developer guardrails off) keeps the hooks silent; the map's `advanced` false gives the base map (guardrail titles, details `guardrail_categories` only, no file cards); otherwise the full map and file cards. The `prime-code-guardrails` skill, which called `/guardrails` directly, is removed; guardrails come only through the `/dev` routes. Installs from 1.4.0 or earlier alphas should remove it. The session reminder is now only a pointer to the skill.

## What changed in alpha.5

Hooks push context instead of asking for a whole-repository dump: `prime_hooks.py session` injects a small security map at session start, resume and compaction, and `prime_hooks.py file` injects one security card per file read or edited, once per session. They use the hooks' own browser login (`prime_hooks.py login`, OAuth client `prime-hooks`, refreshed silently; `PRIME_PAT_TOKEN` without a browser), send it only to the default or an approved origin, and fall back to the static reminder. The skill uses the new MCP tools `get_developer_security_map`, `get_developer_security_files` and `get_developer_security_details`; `get_developer_guardrails` and `get_developer_security_context` are gone.

## What changed in alpha.4

The skill is renamed `prime-developer-security` and calls the Prime MCP server's developer tools instead of the bundled Python REST helper, which is removed. The Codex and Copilot plugins now connect the MCP server like the Claude Code and Cursor plugins. The version advances because native Claude updates report an unchanged version as up to date and keep the cached skill.

## Local checks

- `python3 -m unittest discover -s tests -v`, `node --test tests/opencode.test.mjs tests/pi.test.mjs`, and `claude plugin validate` for dev, operator and root marketplace.
- Dev manifests, marketplaces and the Pi `package.json` share one version; each plugin MCP server logs in with its client id.

## Real-client acceptance

Deploy front-service with the developer MCP tools and the `developer-security` flag on for the test account first. For each client:

1. Install the plugin (or skill plus manual MCP for OpenCode/Pi), log in to the MCP server, and confirm the `get_developer_*` tools are listed. For a dev origin, approve it with `prime_hooks.py --approve-origin`, then run `prime_hooks.py login`; trust the hooks in Codex with `/hooks`. For dev, launch Claude Code with `PRIME_API_URL` set to the dev front-service origin; other clients need a manual MCP entry for that origin.
2. Confirm the security context reaches the model at startup, resume and compaction (a login prompt before the hooks login), and that context arrives once for each file the agent reads and again on its first edit (also through a shell command), also in a second repository, under the same `context_id`, within the client's hook context limit. After the first edit the agent offers a plan review once, and after a push it offers a PR review once.
3. In a connected repository, ask for a change: the agent uses the pushed context, calls `get_developer_security_context` for files without context and `get_developer_security_details` only for touched items, applies guardrails and names them. In an unconnected repository it says Prime has no stored findings or guardrails for it.
4. Ask for a plan review: `create_developer_security_plan`, the agent keeps implementing and checks `get_security_review_brief` with its `security_review_id` as `doc_id` until `COMPLETED`, then applies the recommendations and treats threats as reference only; the review appears in the developer UI, not in the regular review list.
5. Ask for a PR review: `start_developer_pr_review` starts Prime's PR review flow, `get_developer_pr_review` is polled to `COMPLETED`, and the agent reports Prime's issues without reviewing the diff itself.
6. Confirm a mitigation report is sent only after explicit developer confirmation.
7. Turn the `developer-security` flag off (403): the hooks show the contact notice once, and MCP-only clients get it from the server instructions with no developer tools listed. Turn developer guardrails off in account settings: the hooks stay silent and tools return 409. With `advanced_enabled` false (`advanced: false`): only guardrail rules arrive, no file cards, and the agent uses only details `guardrail_categories`. In every case the agent continues ordinary coding without other API workarounds.
8. Validate update/uninstall/restart without duplicate skills or MCP servers, including when the operator plugin is also installed.

## Publication

Publish only the client subset that passed acceptance, pinned to a reviewed immutable reference. Older backends without the developer MCP tools cannot serve this version.
