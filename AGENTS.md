# Capital Compiler

- Run `python3 -m unittest discover -s tests -v` before handing off a code change. Run `node --check frontend/app.js` for dashboard changes.
- Use only synthetic warehouse data in the demo and tests. Check money in integer minor units against independent expected results.
- Create new Git worktrees under `~/worktrees/<repository-name>/<branch-name>` by default. Replace `/` in the branch name with `-` in the path. Create parent directories as needed and reuse an existing worktree for the same branch.
- Keep worktrees outside the repository directory and honor explicitly specified worktree paths. Obtain explicit permission before overwriting or removing a worktree. Use `git worktree remove` when removal is authorized.
