# API Code Review Remediation Plan

> **For implementation:** Work through the checkboxes in order. Write and
> run each regression test before changing production code. Do not commit
> without approval.

**Goal:** Fix the four findings from the API implementation review without
changing the legacy database schema.

**Approach:** Secure sidecar access at the filesystem boundary, return JSON
for CSV errors, and correct the shared FITS parser. Preserve existing response
contracts and successful archive behavior.

**Technology:** Django, Django REST Framework, Python, SQLite test fixtures.
**Contract:** `IHWApp/api/openapi/v1/bundled/openapi.yaml` and
`docs/API_EXAMPLES.md`.

## Constraints and review focus

- Never migrate or alter the legacy MariaDB schema; live MariaDB access is not
  required for the regression tests below.
- Keep FITS search order `.fit`, `.fits`, `.hdr`; keep `.lbl` for labels and
  preserve the existing first catalog path behavior.
- Do not check a path and then reopen it by name: read the same safely opened
  regular-file descriptor to avoid symlink and replacement races.
- Test traversal, absolute paths, intermediate and final symlinks, and
  non-regular files; no outside content may be returned or reported present.
- Test valid CSV as well as invalid filters and rejected projections; an error
  must not be rendered by the CSV renderer.
- FITS tests must cover `ENDTIME`, a true `END` card, missing `END`, a quoted
  slash, an outside comment, doubled quotes, and an unquoted value.

## 1. Confine archive sidecars (high)

**Files:** `IHWApp/core/archive_files.py`, `IHWApp/core/fits_utils.py`,
`IHWApp/api/views.py`, `IHWApp/api/serializers.py`,
`IHWApp/search/views.py`; tests in `IHWApp/api/test_observation_views.py`,
`IHWApp/api/test_files.py`, and `IHWApp/search/tests.py`.

The API sidecar endpoints and file availability flags currently construct
filesystem paths from catalog data. The HTML observation detail and sidecar
views use the same path-based finders and must not retain the same escape.

- [x] Add failing tests for FITS and PDS endpoints and their availability
  flags using `../`, an absolute catalog directory, an intermediate symlink,
  a final sidecar symlink, and a non-regular file. Assert outside content is
  never returned, flags do not report unsafe paths as present, and unsafe or
  inaccessible paths produce the existing `archive_unavailable` error rather
  than a successful response. Add equivalent HTML-view tests.
- [x] Add tests preserving valid `.fit`, `.fits`, `.hdr`, and `.lbl` behavior,
  JSON/text responses, missing-sidecar 404, and unavailable-root 503. Check
  multiple candidate extensions and descriptor cleanup on success and failure.
- [x] Run the targeted API and search tests; confirm the unsafe-path cases fail
  for the expected reason. From `IHWApp/`, use the environment shown in
  section 5 and run `../venv/bin/python manage.py test
  api.test_observation_views api.test_files search.tests`.
- [x] Extract or reuse the descriptor-relative, `O_NOFOLLOW` and regular-file
  checks from `open_catalog_file`. Validate catalog directory and filename
  components before deriving a sidecar name. Open candidates relative to the
  archive root; close every directory and file descriptor on all paths.
- [x] Make FITS and PDS readers consume the safely opened file, not a
  reconstructed path. Preserve the existing `read_fits_header(path)` callers
  or update all callers and tests consistently. Apply the same confined lookup
  to API availability flags and HTML sidecar access. Preserve normal response
  shapes and error semantics.
- [x] Run the targeted tests and existing download tests; verify they pass.

Verification: the full SQLite suite passed 169 tests; OpenAPI lint passed.
Sidecar flags return `null` when the path cannot be safely checked. Live
archive behavior remains to be verified.

## 2. Return JSON for CSV validation errors (medium)

**Files:** `IHWApp/api/views.py`; tests in
`IHWApp/api/test_observation_views.py`.

- [x] Add a test requesting `Accept: text/csv` with `limit=0`, an invalid
  filter, and inverted bounds. Each must return HTTP 400, JSON content, and
  the standard error envelope. Retain the existing `fields`/`expand` error
  tests and successful streaming CSV test.
- [x] Run the new tests and confirm they fail because rendering the error
  raises `TypeError`. Also cover a rejected HTTP method.
- [x] Ensure error responses for `ObservationListView` select JSON before
  rendering, while successful CSV responses remain streaming CSV.
- [x] Run the CSV tests and verify both error and successful export behavior.

Verification: the full SQLite suite passed 174 tests with the existing 31
schema-comment warnings. Live MariaDB behavior remains unverified.

## 3. Recognize the exact FITS END keyword (medium)

**Files:** `IHWApp/core/fits_utils.py`; tests in `IHWApp/core/tests.py` and
`IHWApp/api/test_observation_views.py`.

- [x] Add a FITS fixture with `SIMPLE`, `ENDTIME`, `OBJECT`, and a true `END`
  card. Assert all four cards are read and `OBJECT` appears in the summary;
  assert a header without a true `END` raises `ValueError`. Cover the API
  JSON and text response using the same fixture.
- [x] Run the new tests and confirm the current parser stops at `ENDTIME`.
- [x] In the shared header reader and `get_header_summary`, recognize only
  `END` starting in column 1 with the rest of the card space-padded.
- [x] Run the FITS tests and verify they pass.

Verification: the full SQLite suite passed 177 tests with the existing 31
schema-comment warnings. Live archive behavior remains unverified.

## 4. Parse quoted FITS values correctly (low)

**Files:** `IHWApp/core/fits_utils.py`; tests in `IHWApp/core/tests.py` and
`IHWApp/api/test_observation_views.py`.

- [x] Add tests asserting `OBJECT = '1P/Halley' / comet` produces
  `1P/Halley`, `OBSERVER = 'O''Brien / team' / comment` retains the slash
  and embedded quote as `O'Brien / team`, and `BITPIX = 16 / comment`
  remains `16`. Verify the API summary and unchanged raw cards.
- [x] Run the new tests and confirm quoted values are truncated.
- [x] Parse the comment delimiter only outside quoted strings, treating doubled
  FITS quotes as an escaped quote. Keep existing unquoted and blank values
  compatible.
- [x] Run the FITS and API tests and verify they pass.

Verification: the full SQLite suite passed 179 tests with the existing 31
schema-comment warnings. Live archive behavior remains unverified.

## 5. Final verification and tracking

- [x] From `IHWApp/`, run the full SQLite suite:

  ```bash
  DJANGO_ENV_FILE=/dev/null DJANGO_TESTING=1 DJANGO_FORCE_SCRIPT_NAME= \
    ../venv/bin/python manage.py test
  ```

- [x] Confirm the suite passes; distinguish the existing 31 SQLite
  schema-comment warnings from failures. Run `git diff --check`.
- [x] If response contracts change, update OpenAPI source, regenerate both
  bundles, run Redocly lint and compatibility checks, and update
  `docs/API_EXAMPLES.md`; otherwise leave the contract unchanged.
- [x] Mark completed checkboxes here and update the code-review entry in
  `docs/TODO.md`. Record any remaining live-archive or MariaDB verification
  limitations without marking them complete.
