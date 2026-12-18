# Branching

## Branches

| Branch | Purpose | Who merges into it |
|---|---|---|
| `main` | Stable. Tagged releases only. | The owner, from `develop`, with `--no-ff` |
| `develop` | Integration branch. | Feature branches, with `--no-ff` |
| `feature/<module>-<name>` | One module's work, e.g. `feature/m0-foundation` | nobody (merged into `develop`) |
| `fix/<name>` | A bug fix | `develop` |
| `docs/<name>` | Documentation only | `develop` |

## Rules

1. **Never push directly to `main`** after the baseline commit. `main` receives merges from `develop` only, and only by the owner.
2. **Never force push.** Never rewrite history. Never delete a remote branch.
3. Commit to the current feature branch after each finished task, in small logical commits.
4. When a whole module passes its tests, merge it into `develop` with `--no-ff`, then push `develop` and the feature branch.
5. Commit messages follow Conventional Commits: `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`.

## Never commit

`.env*` (except `.env.example`), `*.db`, `*.db-wal`, `*.db-shm`, `storage/`,
dataset and image folders, manifests containing personal data, model checkpoints
(`*.pt`, `*.pth`, `*.onnx`, `*.ckpt`), `node_modules`, virtualenvs, `.next`,
`__pycache__`, build output, logs, any file over 50 MB, the BACKUP folder, and
`.claude-context/`.

`.gitignore` enforces this. It is only ever extended additively — existing lines
are never removed or weakened.

## If the remote has unrelated history

Do **not** merge it. Push local work to `import/local-baseline` instead and note
it in `.claude-context/MORNING_REPORT.md`.

## If pushing fails

Stop pushing, keep the local commits, and record the exact commands the owner
must run in `.claude-context/MORNING_REPORT.md`. Do not ask for tokens.

## Typical flow

```bash
git switch develop
git switch -c feature/m1-identity
# ... work, small commits ...
git switch develop
git merge --no-ff feature/m1-identity
git push origin develop feature/m1-identity
```
