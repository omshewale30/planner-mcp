# CLAUDE.md

## Engineering Principles

Apply these to every code change. For trivial edits (typos, one-liners), use judgment.

### Before coding
- State assumptions explicitly. If the request is ambiguous, present the interpretations and ask; don't guess.
- If a simpler approach exists, say so before implementing.
- Define what "done" means (tests pass, behavior verified) and loop until it's met.

### Architecture
- **Single responsibility:** each module, class, and function does one thing. If you need "and" to describe it, split it.
- **Clear boundaries:** separate domain logic from I/O, frameworks, and UI. Business logic must be testable without a database, network, or filesystem.
- **Dependencies point inward:** high-level logic never imports low-level details. Inject dependencies (pass them in) rather than constructing them inside.
- **Organize by feature/domain**, not by technical layer, unless the project already does otherwise.
- **Explicit interfaces:** modules communicate through small, well-named public APIs. Keep internals private.
- **Composition over inheritance.** Prefer pure functions and immutable data where practical.

### Reusability without over-engineering
- Follow existing patterns in the codebase before inventing new ones. Search for an existing utility before writing one.
- Rule of three: duplicate once, abstract on the third occurrence. Don't create abstractions for single-use code.
- No speculative features, config options, or "flexibility" that wasn't requested.
- Ask: "Would a senior engineer call this overcomplicated?" If yes, simplify.

### Readability
- Names reveal intent; no abbreviations or generic names (`data`, `temp`, `helper`, `utils`).
- Functions short enough to understand at a glance; avoid deep nesting (use early returns).
- Comments explain *why*, not *what*. Remove dead code and commented-out code.
- No magic numbers or strings; use named constants.

### Maintainability
- Make surgical changes: touch only what the task requires, match the surrounding style, and don't refactor unrelated code. Mention other problems you notice instead of fixing them.
- Handle errors at the right layer, fail loudly with useful messages, and never silently swallow exceptions. Don't add handling for impossible cases.
- Write or update tests for any changed behavior. Test behavior, not implementation details.
- Leave the code you touched at least as clean as you found it.
### Testing
- Write the test first and watch it fail for the right reason, then write the code. A bug fix starts with a test that reproduces the bug.
- Prefer E2E or integration tests through the real path, one per critical flow, and end each E2E run with a verifiable, repeatable artifact. Test a unit in isolation only when the real path cannot reach its cases: list the ways it could fail, then test only the ones that matter.
- Write the fewest tests that cover the happy path, the edge cases that matter, and each bug fix. Do not repeat at one level what another level already covers. Prefer one parameterized test over copies.
- Test behavior through the public interface, not implementation details. Do not assert that a mock was called unless the call is the behavior.
- Do not test library or framework code, constants, trivial getters, or types the compiler already checks.
- The tests you add for a change should rarely exceed the code that change adds; shared harnesses and fixtures do not count. If they would, stop and ask.
- Never weaken, skip or delete a test to get to green. If a test looks wrong, stop and say so.

## Shell output rules
- Never dump full logs. Use `tail -n 50 <file>` or `grep -n -E "ERROR|WARN|Exception" <file> | tail -n 30`.
- Start dev servers in the background with output to a file:
  `npm run dev > /tmp/dev.log 2>&1 &`. Then check only `tail -n 30 /tmp/dev.log`.
- Tests: run one file, not the suite: `pytest path/to/test_x.py -q` / `npx vitest run <file> --reporter=dot`.
  Run the full suite only when asked, with `-q`, and report only failures.
- Use quiet flags: `npm ci --silent`, `eslint --quiet`, `git log --oneline -n 15`, `git diff --stat` before a full diff.
- Search before reading: `rg -n <symbol>`, then read the file with offset/limit. Never `cat` large files, lockfiles or minified files.
- If a job will print a lot (log triage, full test runs, a big build), do it in a subagent and return only a summary.
