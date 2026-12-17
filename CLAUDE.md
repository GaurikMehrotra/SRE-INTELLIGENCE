# Instructions for Claude

## Commit authorship

Make every commit in this repository as the repository owner, Gaurik Mehrotra, never as Claude.

Before the first commit of a session, set the identity from the owner's latest merge commit on `main`:

```bash
git config user.name "Gaurik Mehrotra"
git config user.email "$(git log -1 --merges --format=%ae origin/main)"
```

- Do not add `Co-Authored-By: Claude` or `Claude-Session:` trailers to commit messages.
- Never rewrite or force-push history to change the author of existing commits.
- Name branches by topic, for example `fix/...`, `docs/...` or `feat/...`, never `claude/...`.
