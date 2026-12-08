# Connect the Prime MCP server

The developer tools live on the Prime MCP server, `https://api.primesec.ai/mcp`. Users log in through the browser; never ask for a token in chat.

## Plugin installations

The Claude Code, Codex, GitHub Copilot CLI and Cursor plugins connect the server as `prime`. Log in once:

| Client | Log in |
|---|---|
| Claude Code | `/mcp`, select the Prime server, then **Authenticate** |
| Codex | `codex mcp login prime` |
| GitHub Copilot CLI | `/mcp auth prime` |
| Cursor | **Cursor Settings** → MCP → log in to `prime` |

## Other clients

OpenCode, Pi and skill-only installations do not connect the server. Add it yourself as described in [MCP Server](https://github.com/PrimeSecurityAI/prime-security-ai-plugins#mcp-server); for OpenCode, run `opencode mcp auth prime` afterwards. Pi has no built-in MCP client and needs an MCP extension.

## Security context hooks

The Claude Code, Codex, GitHub Copilot CLI and Cursor plugins run `scripts/prime_hooks.py` (`python3`, Git) to push security context: for the working directory's repository at session start, resume and compaction, and for each file the agent reads or edits in any repository (on advanced accounts again on its first edit, including files changed through the shell or by hand in the working directory's repository, read from `git status`), all in one Prime session per agent session. Each hook sends only repository identities and relative paths, finishes within the 5-second hook timeout, and prints nothing on failure; at session start it falls back to a static reminder.

The hooks call the Prime API with their own browser login, separate from the MCP login. Log in once; at session start the hooks ask the agent to run it when you are not logged in:

```bash
python3 "<skill-directory>/scripts/prime_hooks.py" login
```

It listens on `127.0.0.1` and opens the browser; click **Authorize**. Agents run it outside their command sandbox. The login is saved to `${XDG_CONFIG_HOME:-$HOME/.config}/prime-security/hooks-login-<host>.json` (mode 600, one per API origin), and the hooks refresh its 1-hour token silently. It shows under **Settings > Access > API Token** as "Prime plugin hooks login", where you can revoke it; it lasts up to 60 days. On machines without a browser, set `PRIME_PAT_TOKEN` in the environment that starts the client instead. Never paste a token into chat.

In Codex, run `/hooks` and trust the Prime hooks; installing the plugin does not trust them. Per-session state (context id, files already sent, each folder's repository) is kept in `${XDG_CACHE_HOME:-$HOME/.cache}/prime-security/sessions/`.

## Custom API origin

Only the Claude Code plugin's MCP connection reads `PRIME_API_URL` (default `https://api.primesec.ai`) from the environment that starts it. Other clients always use the default origin; for another deployment, add the server manually with that origin's `/mcp` URL.

The hooks also read `PRIME_API_URL`, but send the token only to `https://api.primesec.ai` or to an origin you approved. This is defense in depth against a cloned repository's project settings pointing the hooks elsewhere; project settings can also define their own hooks, so review a repository's agent settings before trusting it. To trust a deployment, check the exact HTTPS origin and save it once from a terminal:

```bash
python3 "<skill-directory>/scripts/prime_hooks.py" --approve-origin https://prime.example.com
```

This only writes `~/.config/prime-security/approved-origins.json` in your account's home directory (mode 600 in a mode 700 directory), ignoring `XDG_CONFIG_HOME` and `HOME` so project environment cannot swap it; it makes no API request. Wildcards and sibling domains are not trusted, redirects are refused, and removing an origin from that JSON list revokes it. Unapproved origins get the reminder only. The hooks honor the standard proxy (`HTTPS_PROXY`, `NO_PROXY`) and CA bundle (`SSL_CERT_FILE`) variables.

## Troubleshooting

| Symptom | Fix |
|---|---|
| No Prime tools | Connect the server as above and restart the client. |
| Prime tools listed but no `get_developer_*` tools | Developer security is not enabled for the account: contact your account team or Prime admin. |
| 401 | Log in again with the client's command above. |
| Only the reminder, no security context | Run the hooks login above, approve a custom origin, trust the hooks, and check the repository has an `origin` remote on GitHub, GitLab or Bitbucket. |
| 403 developer security not enabled | Contact your account team or Prime admin to enable it. |
| 409 `developer_feature_disabled` | Developer guardrails are off, or the account has base developer security (guardrails only) and called an advanced tool. |
