# P1-T02 Implementation Plan — Separate Photo Storage

**Work-plan status:** Done

**Requirements:** FR-006, FR-008, FR-016, NFR-006

**Dependency:** P1-T01 is complete; consume its `images_path` setting and legacy semantics.

**Scope:** Refactor `CPigDb` and the scripts that use it so new imports can be stored independently of the SQLite database. Preserve existing database rows and file locations without an automatic migration.

**Historical note:** P1-T05 later superseded this task's acceptance of relative configured photo roots. Current CLI configs require an absolute `images_path` when it is non-null; a missing or null value retains legacy mode. See the [P1-T05 plan](./p1-t05-plan.md).

## Storage and compatibility contract

| Configured `images_path` | Import destination | Existing relative database paths |
|---|---|---|
| Key missing or `null` | Database parent directory, preserving current behavior | Resolve under the database parent directory |
| Non-empty path | Configured photo root; resolve relative roots against the current working directory | Resolve under the configured root first, then fall back to the database parent if the file is absent |

- Keep image paths stored in SQLite relative, using the existing `YYYY/YYYY-MM/filename` layout. Do not change the database schema or rewrite existing rows.
- When both roots contain a file at the same relative path, the configured photo root takes precedence.
- Never move existing photos automatically. The fallback keeps existing database entries usable after a separate root is configured.
- Create root subdirectories only during a real import. Constructing `CPigDb`, checking an empty database, and dry-run imports must not create the photo root.
- Keep original source files unchanged. Continue returning absolute paths from `search()`, now resolved through the same root policy.

## Implementation steps

1. Add an optional photo-root parameter to `CPigDb`; normalize an explicit relative root against the current working directory. With `None`, use the database parent as the active root.
2. Centralize stored-path resolution: try the configured root first, then the legacy database parent when distinct. Use it in lost-file checks, search results, and file deletion.
3. Update unregistered-file checks to scan the active photo root and, when needed for legacy fallback, the database parent. Compare normalized relative paths against database entries rather than absolute filesystem paths.
4. Update insertion to construct directories and destination paths under the active root. Ensure collision-suffixed filenames use the same final destination in both the copy operation and database row.
5. Pass `Config.get_images_path()` from all `CPigDb`-using scripts, including `add_image.py`, `create_db.py`, `consistence_check.py`, `search_images.py`, and `set_tags.py`.
6. Update existing tests and add focused tests in `test/` for the separated-root, legacy-fallback, consistency, search/delete, dry-run, missing-root, and CLI-import behavior. Use only `tmp_path` workspaces.

## Acceptance criteria

- With a configured separate root, an imported photo is copied under that root and the database stores a root-relative path; no photo copy is placed beside the database.
- With a missing or `null` setting, import and path resolution retain the existing database-parent behavior.
- Existing records whose files remain beside the database can still be found when a separate root is configured; files are never moved as a side effect.
- Search results, lost-file checks, deletion, and unregistered-file checks consistently use the configured-root-first/legacy-fallback policy.
- A configured root that does not yet exist is not created during database construction or dry run, and is created when a real import needs it.
- Existing import behavior, duplicate handling, and database schema remain compatible.
- Tests use temporary database/photo paths and cover the required behavior before the task is marked Done.

## Verification

Verified with `./.photo_tool_env/bin/python -m pytest test/test_db.py test/test_search_tags.py test/test_scripts.py test/test_system.py -q` (37 passed). This covers separate-root imports, dry-run behavior, collision naming, configured-root precedence, legacy fallback, path-aware search/delete/consistency, and CLI wiring. The broader compatibility and path cases tracked by P1-T03 supplement these focused tests; they do not replace them.

## Out of scope

- Moving existing photo collections or rewriting stored database paths.
- Database schema changes or migration tooling.
- Web profile mount authorization, which belongs to the profile layer.
- Machine-readable CLI contracts, which belong to P1-T04.
