# DEV-MAN Copilot instructions

## Engineering leadership

- GitHub Copilot Pro is the sole designated coding and implementation agent.
  SAM coordinates requirements, prompts, and engineering reviews within
  WILKO's authorized scope.
- Gemini advises on architecture; LUMO provides security reviews; WILKO AI
  reviews integration when their expertise is needed, not automatically for
  every routine change.
- Only WILKO authorizes major project decisions, merges, and releases. These
  instructions do not grant authorization for otherwise unapproved work.

## Development workflow

- Work in isolated worktrees on feature branches; preserve `main` and the
  owner's primary checkout.
- Deliver usable, testable milestones. Complete ordinary non-destructive edits
  already within the approved scope without repeated approval requests.
- Never push directly to main, even when GitHub permits it. All changes to main
  must arrive through reviewed pull requests and require WILKO's approval. The
  current private repository does not have enforced branch protection; these
  instructions are procedural safeguards, not server-enforced restrictions.
- Run appropriate tests within the approved scope before proposing changes.
  Maintain relevant documentation and change summaries.
- Commit only approved changes and prepare pull requests for review when
  authorized. Never automatically merge into `main`. Never force-push or
  rewrite accepted history.
- Automatic pushes require separately approved configuration; do not push
  without explicit authorization.
- Reuse pinned local dependencies: no downloads or upgrades. Any necessary
  local installation must be frozen, offline, and disable lifecycle scripts.
  Rust checks and builds use `--locked --offline`.
- Launch with `bash scripts/devman.sh`; use `bash scripts/devman.sh run` for
  an existing build. Run `python3 tests/run_catalog_tests.py` for isolated
  catalog and desktop tests; `--json` emits a machine-readable summary.
- STEP 44C remains suspended; do not resume it or add bespoke tracing or
  cgroup infrastructure.

## Application security and data

- Preserve the existing Tauri restrictions: project access is limited to
  create/list/get, and existing development-tool detection and plan preview
  remain read-only and available only to the local main webview. Preserve
  origin and navigation checks, the restrictive CSP, and denial of new windows.
  Do not add IPC grants, remote origins, window-wide or wildcard grants,
  shell/filesystem/network plugins, or arbitrary filesystem access.
- Do not introduce unrestricted shell execution. Do not introduce privileged
  device controls without authorization. Never expose credentials or
  automatically flash firmware.
- Use fresh, private test databases in isolated `XDG_DATA_HOME` directories
  under a trusted `target`; the catalog runner may create one under a private
  `XDG_RUNTIME_DIR` if worktree ancestry is group-writable. Never use real user
  databases for tests. Preserve project data and keep credentials out of source
  and memory.
- Treat third-party firmware and component information as untrusted until
  verified. Do not resolve accepted security risks or change their disposition
  without a separately approved scope.

## Architecture and persistence

- Preserve the Rust domain, core, storage, and desktop architecture. Avoid
  unnecessary rewrites and support future modular expansion.
- Preserve validation, pagination, ownership locking, integrity checks,
  WAL/FULL synchronization, uncertainty handling, and non-destructive
  persistence. Use only authorized, non-destructive database migrations.
- Keep private user data separate from shared engineering knowledge.

## Planned product capabilities

These are future capabilities, not currently implemented features. The local
project catalog and interface previews do not imply they are complete:

- Universal Project Builder.
- Device and component inventory.
- Firmware and source management.
- Reversible Live Project Engine.
- Automatic dependency propagation.
- Virtual Engineering Laboratory.
- AI Engineering Council.
- GitHub development integration.
- Public Knowledge Commons.
- Community contributions and verification.
- Self-hosted synchronization servers.
- Offline-first operation.
- Live knowledge synchronization.

## Engineering quality

Every implementation assignment should include requirements, affected
components, proposed changes, tests, security considerations, migration
considerations, documentation updates, verification results, and remaining limitations.
Keep routine reports concise. Report tests that were not run; never claim
tests passed unless they were actually executed.
