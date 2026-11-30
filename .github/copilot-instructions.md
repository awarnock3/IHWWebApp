# IHW Django Web Application - Copilot Instructions

# GitHub Copilot Instructions

Behavioral guidelines for AI-assisted coding in this repository. Based on the
principles from [Andrej Karpathy's CLAUDE.md](https://github.com/forrestchang/andrej-karpathy-skills/blob/main/CLAUDE.md).

**Tradeoff:** These guidelines bias toward caution over speed. For trivial
one-liner changes, use judgment.

---

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

---

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes,
simplify.

---

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.

When your changes create orphans:

- Remove imports/variables/functions that *your* changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: every changed line should trace directly to the user's request.

---

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:

- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:

```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it
work") require constant clarification.

---

## 5. Bash / Shell Conventions

This is primarily a **macOS utility scripts** repository. The following patterns
are found throughout the codebase.

### Shebangs

The codebase uses `#!/usr/bin/env bash` for portable scripts and `#!/bin/zsh`
only for macOS-specific system scripts (e.g. those touching Keychain, LaunchD,
or Zsh-only builtins). Plain `#!/bin/sh` appears in older uninstall scripts.

### Error handling

Scripts open with `set -euo pipefail` — exit on error, treat unset variables as
errors, and propagate pipe failures. This is standard across all bash scripts in
the repo.

### Output and colors

The codebase uses ANSI escape codes for color-coded output:

```bash
GREEN='\033[0;32m'
RED='\033[1;91m'
RESET='\033[0m'
```

Timestamps are formatted as `date "+%Y-%m-%d @ %H:%M:%S"`. Log files live under
`~/bin/` (e.g. `~/bin/brew_update_logs.txt`).

### Visual separators

80-character dash lines (`---...---`) are used as visual section boundaries in
concatenated output and in long scripts. The pattern is:

```bash
printf '%0.s-' {1..80}; echo
```

### Argument parsing

Scripts use manual `case "$1" in` switching or `while [[ $# -gt 0 ]]` loops
rather than `getopts`. Long and short flag pairings (`-f|--force`,
`-q|--quiet`, `-n|--dry-run`) are the standard form.

### Temporary files and cleanup

Temp directories are created with `mktemp -d` and cleaned up via `trap`:

```bash
TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT
```

### Environment variable controls

Optional debug or artifact-retention behavior is gated by env vars
(`KEEP=1`, `DEBUG_SPLIT=1`) rather than hardcoded flags, keeping the default
execution clean.

### Privileged operations

`sudo` is used only where strictly required. Scripts that need it state so at
the top in a comment and prompt the user before proceeding.

### Interactive menus

Destructive operations (e.g. wiping metadata, uninstalling software) use an
interactive menu with a confirmation step before executing. The pattern is a
`select` or `read -p` prompt.

### New bash script skeleton

When creating a new bash script, the codebase structure looks like this:

```bash
#!/usr/bin/env bash
set -euo pipefail

# ── Colors ────────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[1;91m'
RESET='\033[0m'

# ── Usage ─────────────────────────────────────────────────────────────────────
usage() {
    echo "Usage: $(basename "$0") [options]"
    echo ""
    echo "Options:"
    echo "  -f, --force    Overwrite existing files"
    echo "  -q, --quiet    Suppress output"
    echo "  -n, --dry-run  Show what would happen without doing it"
    echo "  -h, --help     Show this help message"
    exit 0
}

# ── Main ──────────────────────────────────────────────────────────────────────
main() {
    # parse args
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -f|--force)   FORCE=1  ; shift ;;
            -q|--quiet)   QUIET=1  ; shift ;;
            -n|--dry-run) DRY_RUN=1; shift ;;
            -h|--help)    usage ;;
            *) echo -e "${RED}Unknown option: $1${RESET}"; usage ;;
        esac
    done
}

main "$@"
```

**Dos and don'ts for new bash scripts:**

- Do gate optional behavior behind env vars (`KEEP=1`) or flags, not hardcoded values.
- Do use `mktemp -d` + `trap` for any temp directory.
- Do show a confirmation prompt before any destructive action.
- Don't use `ls` to iterate files — use `find` or globs.
- Don't parse `ls` output.
- Don't use `cat file | grep` — use `grep file` directly.

---

## 6. Python Conventions

The Python scripts in this repo are small, self-contained utilities (networking
tools, a Streamlit UI). They do not use `argparse` or complex CLI frameworks.

### Argument parsing

Scripts use `sys.argv` with direct index access for simple positional arguments.
Error messages are printed to `stderr` and the script exits with code `1` on
bad input.

### I/O multiplexing

Telnet/socket scripts use `select.select()` for bidirectional non-blocking I/O
rather than threading.

### Error handling

`try/except` blocks catch specific exceptions and print colored fallback
messages. Bare `except:` clauses are not used.

### New Python script skeleton

```python
#!/usr/bin/env python3
"""One-line description of what this script does."""

import sys

GREEN = "\033[0;32m"
RED = "\033[1;91m"
RESET = "\033[0m"


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <arg>", file=sys.stderr)
        sys.exit(1)

    # ... implementation


if __name__ == "__main__":
    main()
```

**Dos and don'ts for new Python scripts:**

- Do keep scripts self-contained with no external config file dependencies.
- Do use `sys.exit(1)` on failure and `sys.exit(0)` (or implicit) on success.
- Don't add `argparse` unless the script has more than 3 flags.
- Don't import third-party packages without documenting the install step in a comment.

---

## Project Overview

This is a Django web application for the International Halley Watch (IHW) archive, containing metadata from 9 scientific disciplines that observed Halley's Comet during its 1985-1986 apparition. The goal is to provide a searchable interface to help scientists locate observation data files based on date, position, and distance from the sun.

**Key Context:**
- The database schema is **legacy** and **pre-existing** in MariaDB (see `ihwdb2-schema-latest.sql`)
- Django is being built **on top of** an existing relational schema (not using Django's ORM to create tables)
- Data files are stored locally at `/data/working/IHWv2/data`
- The project is designed for long-term preservation (targeting accessibility for scientists in 2061)

## Architecture

### Database Structure

The database has **39 tables** organized into three categories:

1. **Core Metadata Tables** (`idx_meta_*` - 26 tables)
   - `idx_meta_common`: Cross-discipline common metadata for ALL observations
     - Contains: discipline, date_obs, net_num, observer, filename
     - Primary key: `id`
     - Unique constraint: (`discipline`, `idxfileid`, `linenum`)
     - Foreign key to `ihw_files.fileid`
   - Discipline-specific tables (e.g., `idx_meta_amdr`, `idx_meta_lspn`, etc.)
     - Each has a foreign key `meta_common_id` → `idx_meta_common.id`
     - Contains FITS header metadata specific to each subdiscipline

2. **Master Reference Tables**
   - `ihw_network`: 9 scientific disciplines (Amateur, Astrometry, Infrared, etc.)
   - `ihw_subnet`: Subdisciplines within each network
     - Foreign key: `discipline` → `ihw_network.id`
   - `ihw_files`: Maps data files to networks/subnets
     - Primary key: `fileid`
     - Referenced by `idx_meta_common.idxfileid`

3. **Appendix Tables** (`apx_*` - 8 tables)
   - Observatory sites, country codes, observer information

### Schema-Django Integration Pattern

**DO NOT use `python manage.py migrate` to create tables** - they already exist in MariaDB.

Instead:
1. Use `python manage.py inspectdb` to generate Django models from the existing schema
2. Set `managed = False` in model Meta classes (Django won't try to create/alter tables)
3. Define relationships in Django models to match existing foreign keys

### Cross-Network Query Strategy

The primary use case is **cross-discipline search**. The `idx_meta_common` table is the hub:
- Every observation has an entry in `idx_meta_common`
- JOIN to discipline-specific `idx_meta_*` tables via `meta_common_id`
- JOIN to `ihw_network`/`ihw_subnet` for discipline filtering
- JOIN to `ihw_files` via `idxfileid` for file location

**Example query pattern:**
```sql
SELECT c.date_obs, c.observer, c.filename, n.name as network
FROM idx_meta_common c
JOIN ihw_network n ON c.discipline = n.discipline
WHERE c.date_obs BETWEEN '1985-01-01' AND '1986-12-31'
```

## Django Project Structure

```
IHWApp/
├── manage.py
└── IHWApp/          # Django project configuration
    ├── settings.py
    ├── urls.py
    ├── wsgi.py
    └── asgi.py
```

**Current state:** Django 6.0.4 installation with default settings.

**Database configuration:** Currently using SQLite (default). Needs to be configured for MariaDB connection.

## Development Commands

### Virtual Environment

The project uses a Python virtual environment in the `venv/` directory.

```bash
# Activate virtual environment (required before any Django commands)
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Deactivate when done
deactivate
```

### Django Management

**All Django commands require the virtual environment to be activated first.**

```bash
# Working directory for all Django commands
cd IHWApp

# Run development server
python manage.py runserver

# Database inspection (generate models from existing schema)
python manage.py inspectdb > models_generated.py

# Database shell (connect to configured database)
python manage.py dbshell

# Django shell (Python REPL with Django environment)
python manage.py shell

# Run system checks
python manage.py check
```

### Testing

No test framework is currently configured.

### Dependencies

Dependencies are managed in `requirements.txt`:
- Django 6.0.4
- asgiref 3.11.1 (ASGI support)
- sqlparse 0.5.5 (SQL formatting)

## Key Conventions

### Legacy Database Compatibility

1. **Never use migrations to alter the schema**
   - The MariaDB schema is the source of truth
   - Django models should be read-only representations with `managed = False`

2. **Handle schema quirks**
   - Tables use mixed character sets (utf8mb3, utf8mb4)
   - Some tables have AUTO_INCREMENT primary keys (Django will handle with AutoField)
   - Foreign key constraints exist and must be respected

3. **Date/time handling**
   - `date_obs` is stored as `datetime` in MySQL
   - Django will need proper timezone configuration (currently `USE_TZ = True`, `TIME_ZONE = 'UTC'`)

### Naming Conventions

- **Database tables:** Use underscores (e.g., `idx_meta_common`, `ihw_network`)
- **Django models:** Follow Django conventions - class names in PascalCase will map to snake_case table names via `db_table` in Meta

### File Path Conventions

- Data files stored at `/data/working/IHWv2/data` (not in repository)
- Schema dump: `ihwdb2-schema-latest.sql` (in repository root, outside Django project)
- Project plan: `IHW.plan` (context document, not code)

## Important Constraints

1. **Networks and Subdisciplines**
   - 9 primary networks (disciplines)
   - Each network may have multiple subnets
   - Not all networks have subnets (relationship is optional)

2. **Observation Metadata Flow**
   - `idx_meta_common` is mandatory for every observation
   - Discipline-specific metadata in `idx_meta_*` tables is optional
   - A file in `ihw_files` may be referenced by multiple observations

3. **Search Priority**
   - Primary search dimensions: date, sky position (RA/DEC), solar distance
   - Must work across all 9 disciplines simultaneously
   - Performance matters - there are 332,405 entries in `idx_meta_common` alone

## Security Notes

- `SECRET_KEY` in settings.py is insecure and marked for development only
- `DEBUG = True` is set (do not deploy to production as-is)
- No database credentials are currently configured

## Data Archive Context

The 9 IHW disciplines (networks):
1. Amateur Observations (subnets: Drawings, Photography, Spectra, Visual)
2. Astrometry Observations
3. Infrared Observations (subnets: Magnitudes, Photometry, Polarimetry, Spectra)
4. Large-Scale Phenomena
5. Meteor Studies (subnets: Radar, Visual)
6. Near-Nucleus Studies
7. Photometry and Polarimetry Observations
8. Radio Observations (subnets: CN, OH, Radar, Spectral Line, UV)
9. Spectral Observations

Each discipline has its own metadata table (`idx_meta_*`) with domain-specific FITS header fields.
