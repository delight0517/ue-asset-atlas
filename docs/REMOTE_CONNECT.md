# remote-connect (AI Hub component)

Keeps `claude remote-control` alive from the **real** `claude.exe`, so the phone/claude.ai can always reach this PC.
Written so the manual rescue (2026-12-18) never has to be repeated.

## What happened (why this exists)
- Opened PowerShell: `claude` not on PATH -> found `C:\Users\delig\.local\bin\claude.exe` by hand, started
  `remote-control`; the session opened in `C:\WINDOWS\system32`.
- An old `C:\Users\delig\bin\claude.cmd` wrapper set `ANTHROPIC_BASE_URL`, which broke remote-control.
  Now only `claude.cmd.backup-20260826-182129` remains in `~\bin` (no live wrapper). `status` warns if one returns.
- Space Keeper (`%LOCALAPPDATA%\SpaceKeeper\state\history.sqlite`) held no path records; the legacy tree is
  `Desktop\app dev\SpaceKeeper-legacy-20261104`. Facts learned are recorded here instead.

## Facts
| item | value |
|---|---|
| real binary | `C:\Users\delig\.local\bin\claude.exe` (2.1.347 when written) |
| work dir | `C:\Users\delig\Desktop\app dev` (not system32) |
| remote-control flags | `--name`, `--spawn same-dir/worktree/session`, `--capacity N`, `-c` continue |
| model/effort keys | `~/.claude/settings.json` -> `model`, `effortLevel` (CLI one-off: `--model`, `--effort`) |
| logs/state | `%LOCALAPPDATA%\UEAssetAtlas\RemoteConnect\{remote_connect.log,state.json}` |

## Use
```
atlas_aihub.ps1 install remote-connect     # only creates the `remote-connect` shim (no system change)
remote-connect status                      # read-only
remote-connect plan                        # shows exact task / PATH change
remote-connect apply                       # asks y/N, then registers task AtlasRemoteConnect + user PATH
remote-connect model-set -Model sonnet -Effort low    # asks y/N; model-unset restores previous values
atlas_aihub.ps1 remove remote-connect      # runs `uninstall` (asks y/N) then drops the shim
```
The task runs at logon: hidden (wscript+vbs) -> supervisor loop -> clears `ANTHROPIC_BASE_URL`/`ANTHROPIC_AUTH_TOKEN`
in that process -> `claude.exe remote-control`; on exit retries with backoff 10s..5min; single-instance via run.lock.
Verify alive by reading the log (a `started pid` line after logon), not by process lookup.
Change default model later: `remote-connect model-set -Model opus -Effort high`, or `/model` in-session.

## Mac contract (for the mac session)
Same component id `remote-connect`. Add `Tools/remote_connect.sh` with the same actions
(`status|plan|apply|uninstall|model-get|model-set|model-unset|run`), launchd LaunchAgent instead of the task,
`~/.local/bin` in shell profile instead of registry PATH, same settings.json keys, same log/state names under
`~/Library/Application Support/UEAssetAtlas/RemoteConnect`. In `components.json` add a `"macos"` block
(runtime `sh`, commands -> `Tools/remote_connect.sh`) and set `"platforms": ["windows","macos"]`; keep `onRemove: "uninstall"`.
`atlas_aihub.ps1` is Windows-only; the mac side needs its own hub runner reading the same json.
