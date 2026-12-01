# IHW Archive REST API Design

**Status:** Phases 0–2 complete; Phases 3–4 in progress
**Version:** 1.0 (draft)  
**Framework:** Django REST Framework (implementation) + hand-authored OpenAPI 3.1 (contract)  
**Contract:** `api/openapi/v1/openapi.yaml` (source of truth)

## Overview

RESTful API to provide programmatic access to the International Halley Watch archive database. Enables automated data analysis, external visualizations, mobile apps, and third-party integrations.

## OpenAPI Specification (Source of Truth)

**Status:** Phase 0 complete. The full planned v1 contract is at `IHWApp/api/openapi/v1/openapi.yaml` (lint: `cd IHWApp/api/openapi && npx @redocly/cli lint v1/openapi.yaml --config redocly.yaml`; CI: `.github/workflows/openapi-lint.yml`). The local development API is not externally exposed; routes marked for later phases may be described before implementation. **Where this document's examples differ from the spec, the spec wins.**

### Reconciliation with the real schema

The JSON examples in the endpoint sections below were drafted before checking `core/models.py` and are illustrative only. Differences found:

| Draft assumption | Actual schema | Spec decision |
|------------------|---------------|---------------|
| `network` as code string (`AMSN`) | `ihw_network` has `id`, `netnum`, `discipline` (short code), `name` | Observation `network` filter takes discipline codes such as `LSPN`; HTML search continues to use IDs. Responses return `{id, code, name}` |
| Several files per observation | `idx_meta_common.idxfileid` is one nullable FK; a file can serve many observations | `GET /observations/{id}/file/` is singular; independent file search and download use `/files/` |
| `observatory_id`, `created_at`, `updated_at` on observation | Not on `idx_meta_common` | Removed from MVP; observatories deferred to Phase 2 |
| Ephemeris: `heliocentric_distance`, `phase_angle`, `ecliptic_*` | `ihw_ephemeris`: `r`, `delta`, `ra`, `decl`, `theta`, `beta`, `moon`, `psang`, `psamv`, ... matched by UTC date and `comet='Halley'` | Spec uses the real column names; no phase angle or ecliptic coordinates |
| FITS header parsed into key/value JSON | `core.fits_utils` returns raw 80-char cards | JSON returns `cards[]` + `summary`; `text/plain` returns raw cards |
| PDS label parsed into JSON | View reads raw text | JSON returns `{file, total_lines, text}` |
| Metadata `table` per observation | Table chosen via subnet code mapping (`get_discipline_metadata_model`) | Same; 404 if no row |
| `has_metadata`, `files_count`, `links{}` | Not stored | Omitted from v1 |
| `fields`/`expand` params | Response projection changes response shape | Defined in v1: top-level projection on paged list items; observation relations `metadata`, `ephemeris`, and `file` can be expanded |
| Rate-limit error `403` | Should be `429` | Added when throttling lands (Phase 3) |
| Observations without files | Web search excludes `idxfileid IS NULL` | All observation endpoints exclude them; there is no override parameter |

### Contract status

The owner approved this contract on 2026-11-05 and selected MIT for the API/data license. Phase 0 is complete. Examples using sample network IDs or counts are illustrative, not verified against the live database; verify and replace them before a public deployment.


This API is **spec-first**. The OpenAPI 3.1 document is written and reviewed before the views, and the implementation must conform to it. The prose below describes the current contract and separately identifies deferred requirements that must be specified before implementation.

**Why spec-first:** the schema is legacy and the archive targets long-term preservation (2061). A single, versioned, machine-readable contract outlives the code, lets external users generate clients, and prevents the implementation from silently drifting.

### Layout

```
api/openapi/v1/
├── openapi.yaml            # root: info, servers, tags, paths, security
├── paths/                  # one file per resource (observations.yaml, networks.yaml, ...)
└── components/
    ├── schemas/            # Observation, Network, Subnet, Ephemeris, FitsHeader, Error, Page...
    ├── parameters/         # limit, offset, ordering, and resource-specific filters
    ├── responses/          # 400, 404, 429, 503 -> Error
    └── headers/            # X-RateLimit-*, X-API-Version
```

`openapi.yaml` is bundled to a single file (`redocly bundle`) for serving and distribution.

### How the spec is used

| Use | Mechanism |
|-----|-----------|
| Lint/validate | `redocly lint` + `openapi-spec-validator` in CI |
| Serve to users | `GET /api/v1/openapi.yaml` and `/openapi.json`; interactive docs at `/api/v1/docs/` (Swagger UI) and `/api/v1/redoc/` (static assets vendored; no CDN, for offline preservation) |
| Contract tests | `schemathesis` runs against the Django test server; every response must validate against the spec, including `fits-header`/`pds-label` `text/plain` variants |
| Request validation | Query params validated by serializers generated/checked against spec parameter definitions; a test asserts parity |
| Client generation | Optional: published `openapi-generator` clients (Python, JS) built from the bundled spec |
| Drift guard | CI fails if an implemented URL is missing from the spec or vice versa |

### Spec conventions

- Reusable `components` for all schemas; no inline response schemas.
- Every operation has `operationId`, `tags`, and `summary`; use examples verified against real archive rows when the database is available. Current illustrative values are not production data.
- `Page` wrapper schema (`count`, `next`, `previous`, `results`) via `allOf` per resource.
- One `Error` schema (see Error Responses) referenced by all 4xx/5xx.
- Dates `format: date-time` (UTC); distances in AU, angles in degrees stated in descriptions.
- Content negotiation for FITS header and PDS label: `application/json` and `text/plain` responses declared separately.
- `info.version` tracks the API version (`1.0.0`); `servers` URL is configurable per deployment.

## Base URL

```
http://127.0.0.1:8000/api/v1/
```

The OpenAPI server URL is relative to the deployment host. Configure a deployment-specific public URL only if the API is later made externally accessible.

## Authentication

The API is public and read-only; authentication is not part of the current contract. Revisit optional API keys only if a later deployment needs authenticated rate-limit tiers. Write operations and OAuth2 are out of scope.

## Rate Limiting (Phase 3)

- Anonymous clients are limited to 100 requests per hour per client IP.
- API operation responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset`; throttled requests return `429` with `Retry-After`. The static docs/OpenAPI bundle routes are not rate limited.
- Configure a shared Django cache for multi-worker deployments so request counts are consistent between workers.
- If the app is behind a trusted reverse proxy, configure DRF's `NUM_PROXIES` to match the proxy chain so client IP rate-limit keys are reliable.
- Authentication and API keys are not part of the public, read-only v1 contract.

## Common Parameters

All paginated list endpoints support:

| Parameter | Type | Description |
|-----------|------|-------------|
| `limit` | integer | Results per page (default: 50, max: 100) |
| `offset` | integer | Skip N results (for pagination) |

`ordering` and resource filters are operation-specific. For observations, `network` is a comma-separated list of `ihw_network.discipline` codes, `subnet` is an exact `ihw_subnet.subnet` code, and when both are supplied the filters combine with AND. The API names are stable and may differ from the HTML search query-string names; the implementation maps both interfaces onto shared queryset semantics.

The `fields` parameter selects top-level properties on each paged result item; it does not change the pagination envelope, unknown properties return `400`, and `id` remains when the item schema defines it. On observation list/detail operations, `expand` accepts `metadata`, `ephemeris`, and `file`; missing metadata or ephemeris rows are represented as `null`, while file expansion is always present for an exposed observation. If both parameters are supplied, `fields` controls which properties (including expansions) are returned. These Phase 2 query features are implemented.

The observation list also supports `Accept: text/csv`. CSV streams every matching observation and applies the same search filters, but ignores `limit` and `offset`; `fields` and `expand` are rejected because CSV has a fixed column set. Potential spreadsheet formulas in text cells are escaped with a leading apostrophe.

## Endpoints

### Independent file catalog

`GET /api/v1/files/` searches non-`DOCUMENT` catalog entries by `file_id`,
`filename` (case-insensitive substring), `file_type` (exact), `network`
(comma-separated discipline codes), or `subnet` (exact). Filters combine
with AND. `GET /api/v1/files/{id}/` returns one entry, and
`GET /api/v1/files/{id}/download/` streams the file as an attachment.
`POST /api/v1/evaluate/` supports the equivalent `GetFiles` list rule.
Classification uses the catalog type, not the filename extension.

The database remains searchable without an archive. Each result reports
`availability`: `available` if a recorded path can be opened as a regular
file, `missing` if all recorded paths are absent under an accessible root,
or `unknown` if the root, path, or file cannot be safely checked or no path
is recorded. Paths are confined to `IHW_ARCHIVE_ROOT`; symlinks are not
followed. Download rechecks availability and returns 404 for missing entries
or files, and 503 for unknown availability. A readable directory is treated
as a mounted archive; an empty unmounted mountpoint cannot be detected by
this policy. Availability is a snapshot, not a filter or integrity check.

### Observations

#### List/Search Observations

```http
GET /api/v1/observations/
```

**Query Parameters:**

| Parameter | Type | Description | Example |
|-----------|------|-------------|---------|
| `start_date` | ISO 8601 | Observations on or after this date | `1985-12-01` |
| `end_date` | ISO 8601 | Observations on or before this date | `1986-01-15` |
| `network` | string or comma-separated strings | Filter by network discipline code (`ihw_network.discipline`) | `LSPN` |
| `subnet` | string | Exact `ihw_subnet.subnet` code; combined with `network` using AND | `AMV` |
| `observer` | string | Filter by observer name (partial match) | `Smith` |
| `min_solar_distance` | float | Minimum heliocentric distance (AU) | `0.5` |
| `max_solar_distance` | float | Maximum heliocentric distance (AU) | `2.0` |
| `file_type` | string | Case-insensitive archive file type match | `data` |
| `syscode`, `object` | string | Exact system code; object name substring, case-insensitive | `ASTR`, `HALLEY` |
| `net_num`, `file_id`, `filename` | integer, integer, string | Exact observation identifier or file ID; filename substring | `7`, `123`, `halley` |
| `min_ra`, `max_ra`, `min_decl`, `max_decl` | float | Daily Halley ephemeris position in J2000 degrees | `350`, `10`, `-5`, `5` |
| `astrom_min_ra`, `astrom_max_ra`, `astrom_min_decl`, `astrom_max_decl` | float | Corrected astrometry position in degrees | `350`, `10`, `-5`, `5` |
| `astrom_min_magnitude`, `astrom_max_magnitude`, `astrom_acceptance`, `astrom_image_quality` | float, float, string, string | Astrometry total magnitude, acceptance (`A`/`D`), and image quality | `6`, `8`, `A`, `G` |
| `amvis_min_magnitude`, `amvis_max_magnitude` | float | Inclusive visual magnitude bounds, excluding flagged magnitude limits | `6`, `8` |
| `amvis_min_tail_length`, `amvis_max_tail_length` | float | Inclusive primary visual tail length bounds in degrees | `1`, `5` |
| `amdr_instrument`, `ampg_emulsion`, `amsp_instrument` | string | Case-insensitive exact drawing instrument, photographic emulsion, or spectroscopy instrument | `TE`, `Kodak`, `SP` |
| `irim_filter`, `irph_type` | string | Case-insensitive exact IR imaging filter or photometry type | `K`, `flux` |
| `irsp_min_wavelength`, `irsp_max_wavelength` | float | IR spectral interval overlap in microns | `3.1`, `3.7` |
| `irsp_min_resolution`, `irsp_max_resolution` | float | IR spectral resolution bounds in microns | `0`, `0.1` |
| `spectra_min_wavelength`, `spectra_max_wavelength` | float | Spectroscopy interval overlap in angstroms | `4000`, `5000` |
| `spectra_min_resolution`, `spectra_max_resolution`, `spectra_quality` | float, float, string | Stored spectroscopy resolution in angstroms and case-insensitive exact quality | `0`, `5`, `good` |
| `pflx_filter`, `pflx_min_log_flux`, `pflx_max_log_flux` | string, float, float | Flux filter and inclusive log10 flux bounds (erg/s/cm²/angstrom) | `CN`, `-14`, `-12` |
| `pmag_filter`, `pmag_min_magnitude`, `pmag_max_magnitude` | string, float, float | Magnitude filter and inclusive magnitude bounds | `V`, `6`, `8` |
| `ppol_filter`, `ppol_min_polarization`, `ppol_max_polarization` | string, float, float | Polarimetry filter and inclusive polarization bounds in percent | `V`, `-2`, `5` |
| `psto_filter` | string | Stokes filter name | `V` |
| `lspn_filter`, `lspn_detector`, `lspn_data_quality` | string | Large-scale filter, detector, and quality | `Red`, `CCD`, `Good` |
| `lspn_min_exposure`, `lspn_max_exposure` | float | Inclusive large-scale exposure bounds in seconds | `30`, `120` |
| `nnsn_filter`, `nnsn_data_quality` | string | Near-nucleus filter and quality | `Red`, `Good` |
| `nnsn_min_exposure`, `nnsn_max_exposure` | float | Inclusive near-nucleus exposure bounds in seconds | `30`, `120` |
| `msnrdr_shower`, `msnvis_shower` | string | Case-insensitive exact radar or visual meteor shower name | `ORIONID`, `ORIONID` |
| `msnrdr_min_total_count`, `msnrdr_max_total_count` | integer | Inclusive total radar meteor echo count bounds | `10`, `20` |
| `{subnet}_min_frequency`, `{subnet}_max_frequency` | float | Inclusive stored radio center frequency bounds in MHz | `1600`, `1700` |
| `{subnet}_min_bandwidth`, `{subnet}_max_bandwidth`, `{subnet}_data_type` | float, float, string | Inclusive stored radio bandwidth bounds in MHz and exact data type | `0`, `10`, `LINE` |
| `ordering` | string | `date_obs`, `-date_obs`, `observer`, or `-observer` | `-date_obs` |
| (none) | — | All observation endpoints require an associated archive file | — |

Position bounds must match the same daily Halley ephemeris row; when expanded,
the ephemeris is the first position-matching row. The separate
`solar_distance` remains the value from the first daily row. Astrometry
bounds and flags must match the same astrometry row on an `ASTR` or `ASTROM`
subnet. RA bounds are in `[0, 360)` and wrap through zero when the minimum
exceeds the maximum. Declination bounds are in `[-90, 90]`.
Amateur filters require matching file subnets (`AMV`/`AMVIS`, `AMDR`, `AMPG`,
or `AMSP`) and a metadata row satisfying all filters for that subnet. Different
subnet filters combine with AND. Magnitude bounds exclude nonblank `mag_gt`
flags; tail-only searches do not. Missing metadata does not match. Expanded
metadata may be a different row when multiple metadata rows exist. Examples are
illustrative; live MariaDB schema, flag distributions, and query plans remain
to be verified.

Infrared and spectroscopy filters use the same subnet and same-row rules.
Wavelength bounds match inclusive overlap, requiring both stored endpoints to
be present and ordered; a missing or inverted range never matches a wavelength
search. Resolution bounds are inclusive and nonnegative. Stored spectroscopy
resolution is derived from the archive's text-form `RESOL-SP`; confirm its
normalization and the live database schema before relying on scientific
comparisons. `IRPOL` has no distinct measurement fields in the current model,
so no IRPOL-specific filter is proposed in this batch.

Photometry and polarimetry filters require their corresponding `PFLX`, `PMAG`,
`PPOL`, or `PSTO` subnet and one metadata row matching all filters for that
subnet. Filter names are case-insensitive exact matches. Flux and magnitude
bounds exclude rows with nonblank limit flags; filter-only searches include
them. Missing values do not match a bound, and different subnet filters combine
with AND. Polarization bounds accept signed values. The archive documentation
and schema disagree on the magnitude limit symbol; all nonblank flags are
excluded without interpreting their direction. Live flag values, units, schema
and query plans remain to be verified.

Large-scale and near-nucleus filters require the corresponding `LSPN` or
`NNSN` subnet, and all filters for that subnet must match one metadata row.
Filter names, detector, and stored quality values are case-insensitive exact
matches. Exposure bounds are nonnegative, inclusive, and expressed in seconds;
missing values do not match a bound. Different subnet filters combine with AND.
The quality fields are discipline-specific labels, not a common ranking.
Example values, live schema, and MariaDB query plans remain unverified.

Meteor filters require the matching `MSNRDR` or `MSNVIS` subnet. Radar shower
and count bounds must match one metadata row; missing counts do not match a
bound. Counts are nonnegative integers and bounds are inclusive. Visual total
count bounds are deferred: the schema describes `total_meteor_count` as either
a count or observation duration, so its interpretation needs verification.
Examples, live schema, and query plans remain unverified.

For radio filters, `{subnet}` is one of `rscn`, `rsoc`, `rsoh`, `rsrdr`,
`rssl`, or `rsuv`. All filters for a subnet must match one metadata row;
different subnet filters combine with AND. Frequency bounds compare the
stored center frequency, not an interval derived from bandwidth. Numeric
bounds are inclusive and nonnegative; missing values do not match. Data type
is a case-insensitive exact match. The repository schema labels center frequency
and bandwidth as MHz, while the source FITS headers use Hz. The database import
conversion and live values have **not** been verified; confirm normalization
before interpreting results scientifically. Examples are illustrative.

**Example Request:**

```bash
curl "https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&end_date=1985-12-31&network=AMSN&subnet=AMV&limit=10"
```

**Example Response:**

```json
{
  "count": 1247,
  "next": "https://ihw-archive.example.org/api/v1/observations/?offset=10&limit=10&start_date=1985-12-01&end_date=1985-12-31&network=AMSN&subnet=AMV",
  "previous": null,
  "results": [
    {
      "id": 324005,
      "date_obs": "1985-12-07T00:00:00Z",
      "network": {"id": 1, "code": "AM", "name": "Amateur Studies"},
      "subnet": {"code": "AMV", "name": "Visual Observations"},
      "observer": "John Doe",
      "syscode": "AMV",
      "object": "HALLEY",
      "net_num": 3239,
      "file_id": 456789,
      "file_type": "data",
      "solar_distance": 1.234
    }
  ]
}
```

#### Get Observation Detail

```http
GET /api/v1/observations/{id}/
```

**Example Request:**

```bash
curl "http://127.0.0.1:8000/api/v1/observations/324005/?expand=ephemeris"
```

**Example Response:**

```json
{
  "id": 324005,
  "date_obs": "1985-12-07T00:00:00Z",
  "network": {"id": 1, "code": "AM", "name": "Amateur Studies"},
  "subnet": {"code": "AMV", "name": "Visual Observations"},
  "observer": "John Doe",
  "syscode": "AMV",
  "object": "HALLEY",
  "net_num": 3239,
  "file_id": 456789,
  "file_type": "data",
  "solar_distance": 1.234,
  "note": null,
  "linenum": 42,
  "ephemeris": {
    "date": "1985-12-07",
    "comet": "Halley",
    "r": 1.234,
    "delta": 1.456,
    "ra": 123.456,
    "decl": -12.345
  }
}
```

#### Get Observation Metadata

```http
GET /api/v1/observations/{id}/metadata/
```

Returns discipline-specific metadata from the appropriate `idx_meta_*` table.

**Example Response:**

```json
{
  "observation_id": 324005,
  "table": "idx_meta_amvis",
  "fields": {
    "magnitude": 5.2,
    "magnitude_system": "visual",
    "focal_length": 1200.0,
    "aperture": 200.0,
    "coma_diameter": 15.0,
    "tail_length": 8.5,
    "tail_pa": 270.0,
    "quality": "good",
    "conditions": "clear",
    "seeing": 2.5
  }
}
```

#### Get Observation Ephemeris

```http
GET /api/v1/observations/{id}/ephemeris/
```

Returns ephemeris data for the observation date.

**Example Response:**

```json
{
  "date": "1985-12-07",
  "comet": "Halley",
  "hour": 0.0,
  "jday": 2446402.5,
  "ra": 123.456,
  "decl": -12.345,
  "delta": 1.456,
  "deldot": null,
  "r": 1.234,
  "rdot": null,
  "theta": null,
  "beta": null,
  "moon": null,
  "psang": null,
  "psamv": null
}
```

#### Get Observation File

```http
GET /api/v1/observations/{id}/file/
```

Returns the single `ihw_files` record associated with the observation. This is a database record; use the independent file download endpoint to retrieve its contents.

**Example Response:**

```json
{
  "id": 456789,
  "filename": "amv03239.fit",
  "type": "data",
  "arch_ver": "1.0",
  "filesize_bytes": 2764800,
  "digest": "0123456789abcdef0123456789abcdef",
  "path": "ihw-c-amvis-2-rdr-halley-v1.0/data/1985/12/07/amv03239.fit",
  "archive_available": true,
  "has_fits_header": true,
  "has_pds_label": true
}
```

#### Get FITS Header

```http
GET /api/v1/observations/{id}/fits-header/
```

**Response Formats:**
- Default: `application/json` - FITS cards and a parsed summary
- `Accept: text/plain` - Raw 80-character FITS cards

**Example Response (JSON):**

```json
{
  "observation_id": 324005,
  "file": "amv03239.fit",
  "total_cards": 45,
  "cards": [
    {"line_num": 1, "text": "SIMPLE  =                    T"},
    {"line_num": 2, "text": "BITPIX  =                   16"}
  ],
  "summary": {"SIMPLE": "T", "BITPIX": "16"}
}
```

**Example Response (text/plain):**

```
SIMPLE  =                    T / file does conform to FITS standard             
BITPIX  =                   16 / number of bits per data pixel                  
NAXIS   =                    2 / number of data axes                            
NAXIS1  =                  512 / length of data axis 1                          
NAXIS2  =                  512 / length of data axis 2                          
...
END                                                                             
```

#### Get PDS Label

```http
GET /api/v1/observations/{id}/pds-label/
```

**Response Formats:**
- Default: `application/json` - PDS label text
- `Accept: text/plain` - Raw PDS label text

**Example Response (JSON):**

```json
{
  "observation_id": 324005,
  "file": "amv03239.lbl",
  "total_lines": 12,
  "text": "PDS_VERSION_ID = PDS3\nRECORD_TYPE = FIXED_LENGTH\nTARGET_NAME = HALLEY\nEND\n"
}
```

### Networks & Subnets

#### List Networks

```http
GET /api/v1/networks/
```

**Example Response:**

```json
{
  "count": 9,
  "results": [
    {
      "id": 9,
      "code": "AM",
      "name": "Amateur Studies",
      "subnet_count": 4,
      "observation_count": 12543
    }
  ]
}
```

#### List Subnets

```http
GET /api/v1/subnets/
```

**Query Parameters:**
- `network` - Filter by comma-separated parent network discipline codes, case-insensitively

**Example Response:**

```json
{
  "count": 24,
  "results": [
    {
      "id": 3,
      "code": "AMV",
      "name": "Visual Observations",
      "network": {"id": 1, "code": "AM", "name": "Amateur Studies"},
      "has_metadata_table": true,
      "metadata_table": "idx_meta_amvis",
      "observation_count": 5432
    }
  ]
}
```

### Observatories

#### List Observatories

```http
GET /api/v1/observatories/
```

**Query Parameters:**
- `search` - Search name, location, code

**Example Response:**

```json
{
  "count": 234,
  "results": [
    {
      "id": 1234,
      "system": "OBS001",
      "observatory": "Mount Wilson Observatory",
      "location": "California, USA",
      "longitude": -118.0572,
      "latitude": 34.2242,
      "instrument": "Telescope",
      "subdiscipline": 3,
      "telescope": "Reflector",
      "aperture": 200.0
    }
  ]
}
```

#### Get Observatory Detail

```http
GET /api/v1/observatories/{id}/
```

### Observers

#### List Observers

```http
GET /api/v1/observers/
```

**Query Parameters:**
- `search` - Search observer name

**Example Response:**

```json
{
  "count": 1234,
  "results": [
    {
      "name": "John Doe",
      "observation_count": 45,
      "networks": [
        {"id": 1, "code": "AM", "name": "Amateur Studies"},
        {"id": 2, "code": "PP", "name": "Photometry and Polarimetry"}
      ],
      "date_range": {
        "first": "1985-11-15",
        "last": "1986-04-20"
      }
    }
  ]
}
```

### Ephemeris

#### Query Ephemeris

```http
GET /api/v1/ephemeris/
```

**Query Parameters:**
- `start_date` - ISO 8601 date
- `end_date` - ISO 8601 date
- `comet` - `Halley` (default), `Crommelin`, or `GZ`

The date range is inclusive; an end date before the start date returns 400.

**Example Response:**

```json
{
  "count": 365,
  "results": [
    {
      "date": "1985-12-07",
      "comet": "Halley",
      "r": 1.234,
      "delta": 1.456,
      "ra": 123.456,
      "decl": -12.345
    }
  ]
}
```

#### Get Single Date Ephemeris

```http
GET /api/v1/ephemeris/{date}/
```

Where `{date}` is ISO 8601 format (e.g., `1985-12-07`). Returns all comet
rows for that date, or 404 for an invalid date or when no rows exist.

### Statistics

File counts include all archive files, including those without observations,
and count each distinct MD5 digest once. Per-network file counts use the
network of each file's subnet. Observation and observer statistics include
only file-backed observations. Statistics responses are cached for 24 hours.

#### Overall Statistics

```http
GET /api/v1/stats/summary/
```

**Example Response:**

```json
{
  "total_observations": 69094,
  "total_files": 125000,
  "networks": 9,
  "subnets": 24,
  "observers": 1234,
  "observatories": 234,
  "date_range": {
    "first": "1985-09-06",
    "last": "1989-05-03"
  },
  "perihelion_date": "1986-02-09",
  "peak_observation_date": "1986-03-15",
  "observations_by_network": {
    "AMSN": 12543,
    "LSPN": 8234,
    "PPSN": 15234
  }
}
```

#### Statistics by Network

```http
GET /api/v1/stats/by-network/
```

**Example Response:**

```json
{
  "networks": [
    {
      "network": {"id": 1, "code": "AM", "name": "Amateur Studies"},
      "observation_count": 12543,
      "file_count": 23456,
      "observer_count": 456,
      "date_range": {
        "first": "1985-10-01",
        "last": "1988-12-31"
      }
    }
  ]
}
```

#### Timeline Statistics

```http
GET /api/v1/stats/by-date/
```

**Query Parameters:**
- `interval` - `day`, `week`, `month` (default: `month`)
- `start_date` - Optional start date
- `end_date` - Optional end date

Dates are UTC and inclusive; weeks start on Monday. Empty intervals are omitted.

**Example Response:**

```json
{
  "interval": "month",
  "data": [
    {
      "date": "1985-12-01",
      "observation_count": 1247,
      "networks_active": 5
    },
    {
      "date": "1986-01-01",
      "observation_count": 2345,
      "networks_active": 8
    }
  ]
}
```

## Error Responses

All errors follow consistent format:

```json
{
  "error": {
    "code": "not_found",
    "message": "Observation with ID 999999 not found",
    "status": 404
  }
}
```

**Common Error Codes:**

| HTTP Status | Code | Description |
|-------------|------|-------------|
| 400 | `invalid_parameter` | Invalid query parameter value |
| 404 | `not_found` | Resource not found |
| 503 | `archive_unavailable` | Archive files not available |
| 500 | `internal_error` | Server error |

Rate-limit responses use `429` and the standard `Error` envelope with code `rate_limited`; authentication errors are not part of the current public, read-only contract.

## Response Caching and Headers (Phase 3)

Anonymous API responses include:

```
Content-Type: application/json; charset=utf-8
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1609459200
Retry-After: 30
```

Statistics endpoints use the existing 24-hour server-side cache and return an `ETag` for conditional GET revalidation. The served OpenAPI YAML/JSON bundles are cacheable for one hour and also return an `ETag`. Other live database responses are not cached.

## CORS

API supports CORS for browser-based clients:

```
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, POST, OPTIONS
Access-Control-Allow-Headers: Content-Type, Authorization
```

## Versioning

API version included in URL (`/api/v1/`). Each major version has its own spec directory (`api/openapi/v1/`, `v2/`). Breaking changes increment the version; spec changes are checked with `oasdiff breaking` in CI against the last released spec.

## Client Examples

### Python (requests)

```python
import requests

# Search observations
response = requests.get(
    'https://ihw-archive.example.org/api/v1/observations/',
    params={
        'start_date': '1985-12-01',
        'end_date': '1985-12-31',
        'network': 1,
        'subnet': 'AMV',
        'limit': 10
    }
)
observations = response.json()

# Get specific observation
obs_id = observations['results'][0]['id']
detail = requests.get(
    f'https://ihw-archive.example.org/api/v1/observations/{obs_id}/'
).json()

# Get metadata
metadata = requests.get(
    f'https://ihw-archive.example.org/api/v1/observations/{obs_id}/metadata/'
).json()
```

### JavaScript (fetch)

```javascript
// Search observations
const response = await fetch(
  'https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&network=AMSN&subnet=AMV'
);
const data = await response.json();

// Get metadata
const obsId = data.results[0].id;
const metadata = await fetch(
  `https://ihw-archive.example.org/api/v1/observations/${obsId}/metadata/`
).then(r => r.json());
```

### curl

```bash
# Search observations
curl "https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&network=AMSN&subnet=AMV&limit=5"

# Get observation detail with expanded relations
curl "https://ihw-archive.example.org/api/v1/observations/324005/?expand=metadata,ephemeris"

# Get FITS header as raw text
curl -H "Accept: text/plain" \
  "https://ihw-archive.example.org/api/v1/observations/324005/fits-header/"

# Rate limit check
curl -I "https://ihw-archive.example.org/api/v1/observations/"
```

## Implementation Roadmap

Integration with the existing Django project (`IHWApp/`: apps `core` with `managed=False` models, `search` with HTML views). A new `api` app is added; the existing HTML views and models are reused, not changed. No migrations are run against MariaDB. This is a local development API; the spec may list operations planned for later phases before those routes are implemented.

### Endpoint delivery map

`x-implementation-phase` in the OpenAPI operations records when each operation is implemented; query parameters added to an existing operation carry the same extension. A spec-valid but not-yet-implemented operation or parameter is expected during local development; phase completion requires every item assigned to that phase to be implemented and covered by tests.

| Phase | Contract operations |
|-------|---------------------|
| 1 — Core | `GET /observations/`, `/observations/{id}/`, `/observations/{id}/metadata/`, `/observations/{id}/ephemeris/`, `/observations/{id}/file/` |
| 2 — Extended | `GET /networks/`, `/subnets/`, `/observatories/`, `/observatories/{id}/`, `/observers/`, `/ephemeris/`, `/ephemeris/{date}/`, `/stats/summary/`, `/stats/by-network/`, `/stats/by-date/`, plus observation FITS-header and PDS-label operations |
| Phase 2 query features | `fields` on paginated list operations; `expand=metadata,ephemeris,file` on observation list/detail |

### Phase 0: Contract first
- [x] Reconcile this document with the real schema (see "Reconciliation" above)
- [x] Create `api/openapi/v1/` skeleton; write `Error`, `Page`, common parameters
- [x] Write schemas + paths for the full planned API, with implementation phase marked per operation
- [x] Add CI lint (`redocly lint`; `openapi-spec-validator` deferred to Phase 1)
- [x] Review/approve spec before writing views
- [ ] Replace illustrative example values with values verified from the live database before public deployment

### Phase 1: Core API (MVP)
- [x] Add `djangorestframework`, `django-filter`, `django-cors-headers`, `schemathesis`, `pyyaml` to `requirements.txt`; add `api` app and `rest_framework` to `INSTALLED_APPS`
- [x] Mount `path('api/v1/', include('api.urls'))` in `IHWApp/urls.py`
- [x] Serve bundled spec at `/api/v1/openapi.yaml|json` and Swagger UI/Redoc at `/api/v1/docs/`, `/api/v1/redoc/` (vendored static files)
- [x] Read-only serializers + views for observations (list, detail, metadata, per-observation ephemeris and file) over `IdxMetaCommon`
- [x] Share underlying observation queryset/filter semantics with `search.views.SearchResultsView` in a common module; keep stable API parameter names and translate them internally rather than changing the HTML UI query-string names
- [x] API observation filters: network discipline code(s), exact subnet code, dates, observer, heliocentric-distance range, file type; `network` and `subnet` combine with AND
- [x] `LimitOffsetPagination` (default 50, max 100), `ordering`
- [x] Custom exception handler emitting the spec's `Error` schema
- [x] API GET routes accept URLs with or without a trailing slash (no redirect)
- [x] CORS for API GET, POST, and OPTIONS requests
- [x] Contract tests: test implemented operations against their OpenAPI schemas plus hand-written golden/filter-parity tests; test unimplemented future operations only after their mapped phase lands

### Phase 2: Extended Features
- [x] Add public API discovery endpoints (`GET /identity`, `GET /help`) to the OpenAPI contract and Django API
- [x] Networks, subnets, observatories, observers endpoints
- [x] Date-range and single-date ephemeris endpoints (reuse `IhwEphemeris`; distinct from Phase 1 per-observation ephemeris)
- [x] Statistics endpoints (cached aggregates)
- [x] FITS header / PDS label endpoints reusing `core.fits_utils` and `core.archive_utils`; 503 `archive_unavailable` when unmounted
- [x] Implement `fields` on paginated lists and `expand` on observation list/detail as defined in the v1 spec; contract tests verify partial schemas and null relation behavior

### Phase 3: Hardening
- [x] Anonymous rate limiting at 100 requests/hour per client IP; declare rate-limit headers and `429` in the spec
- [x] Conditional ETags for cached statistics and the served OpenAPI bundles; retain 24-hour statistics caching
- [x] Stream filtered observation results as `text/csv`
- [x] Add an `oasdiff` breaking-change gate for OpenAPI pull requests; added response enum values are downgraded to warnings. A hash-pinned, one-time exception permits the reviewed v1 contract corrections described below.
- [ ] Published client packages generated from the spec (deferred; no release/publishing target selected)
- [ ] API keys (not planned for the public read-only v1 contract)

### Phase 4: Performance & Monitoring
- [x] Keep observation relation expansion and CSV serialization query-bounded; regression tests cover query counts
- [x] Log slow API responses with method, path, status, and elapsed time through the `api.performance` logger
- [x] Evaluate the candidate `idx_meta_common (network_id, date_obs)` index using representative API count and paginated queries
- [x] Review production query plans and any further index candidates with a DBA; do not change the legacy schema or add Django migrations without an agreed SQL patch
- [ ] Integrate usage analytics and error tracking with the deployment's chosen monitoring stack

Monitoring implementation is in progress: opt-in, token-protected request
counters and latency histograms use bounded route, method, and status labels;
the scrape aggregates mod_wsgi processes when configured for multiprocess
mode. Ubuntu Compose assets provide loopback-only Prometheus, Node Exporter,
Grafana, a dashboard, and alert rules. The stack was deployed and verified on
localhost; server7 deployment is not planned for now. Alert notifications require a
separately configured Alertmanager and delivery destination. Existing logs
remain the source for error details. See `deploy/monitoring/README.md`.

The evaluated live MariaDB 11.8.6 instance contained 67,806 observations. On an isolated copy of its schema and data, the optimizer did not choose the candidate composite index for the tested date/network queries, and five warm-cache runs per query showed no consistent improvement. Do not add that index on this evidence; reassess against representative workloads and data on other instances. The live schema is authoritative: the repository's schema dump differs from the evaluated table and should not be used as evidence of its current indexes. Any recommended schema changes require a reusable SQL patch for the database instances.

Read-only technical DBA review of that instance:
- The sampled observation date and date/network queries use `idx_common_date`; unanchored observer substring searches scan observations. Five warm in-process requests had median times of 34 ms for a date/network search, 149 ms for an observer-name search, and 270 ms for the unfiltered observer list. These are not production load measurements. Benchmark application-side caching or query changes before proposing indexes.
- `idx_common_network_id` overlaps the leading column of `uq_common_obs`, but a sampled network lookup used the standalone index. `ihw_files.idx_digest` duplicates the column indexed by `uniq_digest`. Do not drop either without examining other workloads, dependencies, and measured effects.
- The checked observation-to-network, observation-to-file, and file-to-subnet relationships had no orphans. However, 4,823 PPSN observations point to five files in the IHW subnet; confirm whether these shared files intentionally cross network boundaries before adding any cross-table constraint.
- 1,854 historical observations (1835–1911) have no matching Halley ephemeris date, so their solar-distance values are unavailable. The live instance contains 10 network rows, including the IHW archive-wide network, and observations from 1835 through 1989.
- The server reports system time zone `EST` and the session uses `SYSTEM`; observation dates are timezone-naive `DATETIME` values interpreted as UTC by the application. Check ingestion and time-dependent database operations for UTC consistency.

The DBA approved this review. No schema change is justified, so no SQL patch is proposed; deployment-specific workload checks remain outstanding.

### Deferred requirements (phase to be decided)
- [x] Implement the read-only `POST /api/v1/evaluate` contract. The request names one rule (`GetObservations`, `GetNetworks`, `GetSubnets`, `GetObservatories`, `GetObservers`, `GetEphemeris`, or `GetFiles`) and supplies the corresponding GET query parameters as strings in `parameters`. The response echoes `rule` and the input as `params`, sets `status` to `success`, and returns `items` plus their count as a decimal string. Each rule uses its GET's filtering, ordering, validation, `fields`, and applicable `expand` semantics; `offset` and `limit` select the result slice (default 50, maximum 100), with no pagination links. Browser POST requests are allowed through CORS.
- [x] Retain existing resource filters and add case-insensitive substring `name` filters on observers and observatories. Match the observer name and observatory name fields respectively; when both `name` and the existing `search` are supplied, combine them with AND. For example, observer `name=HOBAN` matches `A'HEARN,M/HOBAN,S`. Define the parameters in OpenAPI before implementation and add contract and behavior tests.
- [ ] Consider additional search parameters and discipline-specific metadata filters separately; they are outside the initial `/evaluate` parity scope.

#### Implementation steps
1. [x] Define the six `/evaluate` rules in OpenAPI; lint and bundle the contract.
2. [x] Implement the POST list rules; test filters, validation, CORS, and GET parity.
3. [x] Specify observer and observatory `name` filters in OpenAPI for both GET and their `/evaluate` rules.
4. [x] Implement case-insensitive `name` substring matching, combined with `search` using AND; test GET and POST behavior.
5. [x] Regenerate the OpenAPI bundles and run contract and API tests, including per-endpoint Schemathesis response checks with the documented exception below.

Contract hardening replaces unrestricted `fields` values with resource-specific
projections, constrains common `/evaluate/` numeric strings and file network
codes, and fixes an oversized observation file ID causing an SQLite error.
Numeric string patterns deliberately allow non-ASCII input through to server
validation so that accepted Unicode digits are not excluded. They are not a
complete encoding of numeric ranges or all valid input rules.

The correction narrows the published v1 schema even though the server already
rejected the newly excluded values. `oasdiff` identifies nine breaking changes
against the prior bundle: seven GET projection patterns, one GET file-network
pattern, and the changed `/evaluate/` `oneOf` branches. The owner approved
these corrections; CI applies the enumerated exceptions only to the exact
baseline and revised bundle hashes, and otherwise retains the breaking-change
gate. Generated clients and schema validators may need updating.

Schemathesis 4.33.1 was run against isolated SQLite fixtures on `/evaluate/`,
`/observers/`, `/observatories/`, `/observations/`, `/files/`, `/files/{id}/`,
and `/files/{id}/download/`. Response-contract checks used examples,
coverage, and fuzzing with `positive_data_acceptance` excluded and a higher
test-only throttle: 1,899 generated cases passed with seed 137; stateful
testing was disabled. The full Django suite passed 136 tests, with 31 existing
SQLite schema-comment warnings. An unrestricted run still reports `ST202` when generated
min/max values are inverted: OpenAPI cannot express their comparison, and the
API correctly returns a documented 400. Other validation rules, including
non-ASCII numeric parsing, can also require server-side validation. Thus these
checks do not establish that every schema-valid request succeeds; regular
regression tests cover representative valid and invalid requests separately.

### Definition of done (per endpoint)
1. Defined in the spec with examples
2. Implemented; Schemathesis response checks pass, with any excluded checks and reasons documented
3. Parity with the equivalent web search/detail behavior verified
4. Documented in the rendered docs (automatic from spec)

## Notes

- All timestamps in UTC
- Distances in Astronomical Units (AU) unless noted
- Angles in degrees unless noted
- The API is read-only; the `evaluate` POST performs searches without writing to the archive.
- Archive file downloads require archive to be mounted
- Database-only mode: All metadata endpoints work without archive files
