# IHW Archive REST API Design

**Status:** Design Phase  
**Version:** 1.0 (draft)  
**Framework:** Django REST Framework (implementation) + hand-authored OpenAPI 3.1 (contract)  
**Contract:** `api/openapi/v1/openapi.yaml` (source of truth)

## Overview

RESTful API to provide programmatic access to the International Halley Watch archive database. Enables automated data analysis, external visualizations, mobile apps, and third-party integrations.

## OpenAPI Specification (Source of Truth)

**Status:** Phase 0 started. The MVP spec is at `IHWApp/api/openapi/v1/openapi.yaml` (lint: `cd IHWApp/api/openapi && npx @redocly/cli lint v1/openapi.yaml --config redocly.yaml`; CI: `.github/workflows/openapi-lint.yml`). **Where this document's examples differ from the spec, the spec wins.**

### Reconciliation with the real schema

The JSON examples in the endpoint sections below were drafted before checking `core/models.py` and are illustrative only. Differences found:

| Draft assumption | Actual schema | Spec decision |
|------------------|---------------|---------------|
| `network` as code string (`AMSN`) | `ihw_network` has `id`, `netnum`, `discipline` (short code), `name` | `network` filter takes integer IDs, as the web search does; responses return `{id, code, name}` |
| Several files per observation | `idx_meta_common.idxfileid` is one nullable FK; a file can serve many observations | `GET /observations/{id}/file/` (singular); download endpoint dropped |
| `observatory_id`, `created_at`, `updated_at` on observation | Not on `idx_meta_common` | Removed from MVP; observatories deferred to Phase 2 |
| Ephemeris: `heliocentric_distance`, `phase_angle`, `ecliptic_*` | `ihw_ephemeris`: `r`, `delta`, `ra`, `decl`, `theta`, `beta`, `moon`, `psang`, `psamv`, ... matched by UTC date and `comet='Halley'` | Spec uses the real column names; no phase angle or ecliptic coordinates |
| FITS header parsed into key/value JSON | `core.fits_utils` returns raw 80-char cards | JSON returns `cards[]` + `summary`; `text/plain` returns raw cards |
| PDS label parsed into JSON | View reads raw text | JSON returns `{file, total_lines, text}` |
| Metadata `table` per observation | Table chosen via subnet code mapping (`get_discipline_metadata_model`) | Same; 404 if no row |
| `has_metadata`, `files_count`, `links{}` | Not stored | Omitted; HATEOAS `links` dropped from MVP |
| `fields`/`expand` params | Not needed for MVP | Deferred to Phase 2 |
| Rate-limit error `403` | Should be `429` | Added when throttling lands (Phase 3) |
| Default: all observations | Web search excludes `idxfileid IS NULL` | `has_file` defaults to `true` for parity |

### Open questions for the owner

1. License for the API/data (`info.license` is a placeholder).
2. Network `code` values: the real `ihw_network.discipline` strings could not be read (DB not accessible during Phase 0); examples use IDs only.
3. Should `has_file=false` rows be reachable at all, or always hidden as in the web UI?


This API is **spec-first**. The OpenAPI 3.1 document is written and reviewed before the views, and the implementation must conform to it. Every endpoint, parameter, schema, and error in this document is defined in the spec; the prose below is the human-readable description of that contract.

**Why spec-first:** the schema is legacy and the archive targets long-term preservation (2061). A single, versioned, machine-readable contract outlives the code, lets external users generate clients, and prevents the implementation from silently drifting.

### Layout

```
api/openapi/v1/
├── openapi.yaml            # root: info, servers, tags, paths, security
├── paths/                  # one file per resource (observations.yaml, networks.yaml, ...)
└── components/
    ├── schemas/            # Observation, Network, Subnet, Ephemeris, FitsHeader, Error, Page...
    ├── parameters/         # limit, offset, ordering, fields, expand, date filters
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
- Every operation has `operationId`, `tags`, `summary`, and examples taken from real archive rows.
- `Page` wrapper schema (`count`, `next`, `previous`, `results`) via `allOf` per resource.
- One `Error` schema (see Error Responses) referenced by all 4xx/5xx.
- Dates `format: date-time` (UTC); distances in AU, angles in degrees stated in descriptions.
- Content negotiation for FITS header and PDS label: `application/json` and `text/plain` responses declared separately.
- `info.version` tracks the API version (`1.0.0`); `servers` URL is configurable per deployment.

## Base URL

```
https://ihw-archive.example.org/api/v1/
```

## Authentication

**Phase 1 (MVP):** Read-only, no authentication required  
**Phase 2:** Optional API key for rate limit increases  
**Phase 3:** OAuth2 for write operations (if needed)

## Rate Limiting

- **Unauthenticated:** 100 requests/hour
- **Authenticated:** 1000 requests/hour
- Headers returned: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`

## Common Parameters

All list endpoints support:

| Parameter | Type | Description |
|-----------|------|-------------|
| `limit` | integer | Results per page (default: 50, max: 100) |
| `offset` | integer | Skip N results (for pagination) |
| `ordering` | string | Sort field, prefix with `-` for descending (e.g., `-date`) |
| `fields` | string | Comma-separated field list to limit response size |
| `expand` | string | Comma-separated relations to include (e.g., `metadata,ephemeris`) |

## Endpoints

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
| `network` | string | Filter by network code | `AMSN` |
| `subnet` | string | Filter by subnet code | `AMV` |
| `observer` | string | Filter by observer name (partial match) | `Smith` |
| `min_distance` | float | Minimum solar distance (AU) | `0.5` |
| `max_distance` | float | Maximum solar distance (AU) | `2.0` |
| `has_metadata` | boolean | Only observations with metadata | `true` |
| `has_files` | boolean | Only observations with files | `true` |

**Example Request:**

```bash
curl "https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&end_date=1985-12-31&network=AMSN&limit=10"
```

**Example Response:**

```json
{
  "count": 1247,
  "next": "https://ihw-archive.example.org/api/v1/observations/?offset=10&limit=10&start_date=1985-12-01&end_date=1985-12-31&network=AMSN",
  "previous": null,
  "results": [
    {
      "id": 324005,
      "date": "1985-12-07T00:00:00Z",
      "network": "AMSN",
      "network_name": "Amateur Studies Network",
      "subnet": "AMV",
      "subnet_name": "AMSN Visual Observations",
      "observer": "John Doe",
      "files_count": 2,
      "has_metadata": true,
      "solar_distance": 1.234,
      "links": {
        "self": "https://ihw-archive.example.org/api/v1/observations/324005/",
        "metadata": "https://ihw-archive.example.org/api/v1/observations/324005/metadata/",
        "ephemeris": "https://ihw-archive.example.org/api/v1/observations/324005/ephemeris/",
        "files": "https://ihw-archive.example.org/api/v1/observations/324005/files/",
        "web": "https://ihw-archive.example.org/search/observation/324005/"
      }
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
curl "https://ihw-archive.example.org/api/v1/observations/324005/"
```

**Example Response:**

```json
{
  "id": 324005,
  "date": "1985-12-07T00:00:00Z",
  "network": "AMSN",
  "network_name": "Amateur Studies Network",
  "subnet": "AMV",
  "subnet_name": "AMSN Visual Observations",
  "discipline": 9,
  "discipline_name": "Amateur Studies",
  "observer": "John Doe",
  "observatory_id": 1234,
  "files_count": 2,
  "has_metadata": true,
  "created_at": "2024-01-15T10:30:00Z",
  "updated_at": "2024-01-15T10:30:00Z",
  "ephemeris": {
    "date": "1985-12-07T00:00:00Z",
    "heliocentric_distance": 1.234,
    "geocentric_distance": 1.456,
    "phase_angle": 45.6,
    "ra": 123.456,
    "dec": -12.345
  },
  "links": {
    "self": "https://ihw-archive.example.org/api/v1/observations/324005/",
    "metadata": "https://ihw-archive.example.org/api/v1/observations/324005/metadata/",
    "ephemeris": "https://ihw-archive.example.org/api/v1/observations/324005/ephemeris/",
    "files": "https://ihw-archive.example.org/api/v1/observations/324005/files/",
    "observatory": "https://ihw-archive.example.org/api/v1/observatories/1234/",
    "web": "https://ihw-archive.example.org/search/observation/324005/"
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
  },
  "links": {
    "observation": "https://ihw-archive.example.org/api/v1/observations/324005/"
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
  "observation_id": 324005,
  "date": "1985-12-07T00:00:00Z",
  "heliocentric_distance": 1.234,
  "heliocentric_distance_unit": "AU",
  "geocentric_distance": 1.456,
  "geocentric_distance_unit": "AU",
  "phase_angle": 45.6,
  "phase_angle_unit": "degrees",
  "ra": 123.456,
  "ra_unit": "degrees",
  "dec": -12.345,
  "dec_unit": "degrees",
  "ecliptic_lon": 180.5,
  "ecliptic_lat": -2.3,
  "sun_distance": 1.234,
  "links": {
    "observation": "https://ihw-archive.example.org/api/v1/observations/324005/"
  }
}
```

#### Get Observation Files

```http
GET /api/v1/observations/{id}/files/
```

Lists all associated archive files.

**Example Response:**

```json
{
  "observation_id": 324005,
  "files": [
    {
      "id": 456789,
      "filename": "amv03239.fit",
      "type": "data",
      "size_bytes": 2764800,
      "path": "ihw-c-amvis-2-rdr-halley-v1.0/data/1985/12/07/amv03239.fit",
      "has_fits_header": true,
      "has_pds_label": true,
      "links": {
        "fits_header": "https://ihw-archive.example.org/api/v1/observations/324005/fits-header/",
        "pds_label": "https://ihw-archive.example.org/api/v1/observations/324005/pds-label/",
        "download": "https://ihw-archive.example.org/api/v1/files/456789/download/"
      }
    },
    {
      "id": 456790,
      "filename": "amv03239.lbl",
      "type": "label",
      "size_bytes": 1024,
      "path": "ihw-c-amvis-2-rdr-halley-v1.0/data/1985/12/07/amv03239.lbl",
      "has_fits_header": false,
      "has_pds_label": true,
      "links": {
        "pds_label": "https://ihw-archive.example.org/api/v1/observations/324005/pds-label/",
        "download": "https://ihw-archive.example.org/api/v1/files/456790/download/"
      }
    }
  ]
}
```

#### Get FITS Header

```http
GET /api/v1/observations/{id}/fits-header/
```

**Response Formats:**
- Default: `application/json` - Parsed FITS header as JSON
- `Accept: text/plain` - Raw 80-character FITS cards

**Example Response (JSON):**

```json
{
  "observation_id": 324005,
  "file": "amv03239.fit",
  "header": {
    "SIMPLE": true,
    "BITPIX": 16,
    "NAXIS": 2,
    "NAXIS1": 512,
    "NAXIS2": 512,
    "DATE-OBS": "1985-12-07T00:00:00",
    "OBSERVER": "John Doe",
    "TELESCOP": "200mm Schmidt-Cassegrain",
    "INSTRUME": "CCD Camera",
    "FILTER": "Clear",
    "EXPTIME": 300.0
  },
  "cards_count": 45,
  "blocks_count": 1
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
- Default: `application/json` - Parsed PDS label as JSON
- `Accept: text/plain` - Raw PDS label text

**Example Response (JSON):**

```json
{
  "observation_id": 324005,
  "file": "amv03239.lbl",
  "label": {
    "PDS_VERSION_ID": "PDS3",
    "RECORD_TYPE": "FIXED_LENGTH",
    "RECORD_BYTES": 2880,
    "FILE_RECORDS": 960,
    "LABEL_RECORDS": 1,
    "DATA_SET_ID": "IHW-C-AMVIS-2-RDR-HALLEY-V1.0",
    "PRODUCT_ID": "AMV03239",
    "INSTRUMENT_HOST_NAME": "AMATEUR TELESCOPE",
    "INSTRUMENT_NAME": "VISUAL OBSERVER",
    "TARGET_NAME": "HALLEY",
    "START_TIME": "1985-12-07T00:00:00.000Z"
  }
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
      "code": "AMSN",
      "name": "Amateur Studies Network",
      "description": "Amateur observers worldwide contributed visual observations, drawings, and photographs",
      "subnet_count": 4,
      "observation_count": 12543,
      "links": {
        "subnets": "https://ihw-archive.example.org/api/v1/subnets/?network=AMSN",
        "observations": "https://ihw-archive.example.org/api/v1/observations/?network=AMSN"
      }
    }
  ]
}
```

#### List Subnets

```http
GET /api/v1/subnets/
```

**Query Parameters:**
- `network` - Filter by network code

**Example Response:**

```json
{
  "count": 24,
  "results": [
    {
      "code": "AMV",
      "name": "AMSN Visual Observations",
      "network": "AMSN",
      "network_name": "Amateur Studies Network",
      "discipline": 9,
      "has_metadata_table": true,
      "metadata_table": "idx_meta_amvis",
      "observation_count": 5432,
      "links": {
        "network": "https://ihw-archive.example.org/api/v1/networks/AMSN/",
        "observations": "https://ihw-archive.example.org/api/v1/observations/?subnet=AMV"
      }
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
      "code": "OBS001",
      "name": "Mount Wilson Observatory",
      "location": "California, USA",
      "latitude": 34.2242,
      "longitude": -118.0572,
      "elevation": 1742.0,
      "observation_count": 156,
      "links": {
        "observations": "https://ihw-archive.example.org/api/v1/observations/?observatory=1234"
      }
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
      "networks": ["AMSN", "PPSN"],
      "date_range": {
        "first": "1985-11-15",
        "last": "1986-04-20"
      },
      "links": {
        "observations": "https://ihw-archive.example.org/api/v1/observations/?observer=John+Doe"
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

**Example Response:**

```json
{
  "count": 365,
  "results": [
    {
      "date": "1985-12-07T00:00:00Z",
      "heliocentric_distance": 1.234,
      "geocentric_distance": 1.456,
      "phase_angle": 45.6,
      "ra": 123.456,
      "dec": -12.345,
      "ecliptic_lon": 180.5,
      "ecliptic_lat": -2.3
    }
  ]
}
```

#### Get Single Date Ephemeris

```http
GET /api/v1/ephemeris/{date}/
```

Where `{date}` is ISO 8601 format (e.g., `1985-12-07`).

### Statistics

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
      "code": "AMSN",
      "name": "Amateur Studies Network",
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
| 401 | `authentication_required` | API key required |
| 403 | `rate_limit_exceeded` | Too many requests |
| 404 | `not_found` | Resource not found |
| 500 | `internal_error` | Server error |
| 503 | `archive_unavailable` | Archive files not available |

## Response Headers

All responses include:

```
Content-Type: application/json; charset=utf-8
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1609459200
X-API-Version: 1.0
```

## CORS

API supports CORS for browser-based clients:

```
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, OPTIONS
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
        'network': 'AMSN',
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
  'https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&network=AMSN'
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
curl "https://ihw-archive.example.org/api/v1/observations/?start_date=1985-12-01&network=AMSN&limit=5"

# Get observation detail with expanded relations
curl "https://ihw-archive.example.org/api/v1/observations/324005/?expand=metadata,ephemeris"

# Get FITS header as raw text
curl -H "Accept: text/plain" \
  "https://ihw-archive.example.org/api/v1/observations/324005/fits-header/"

# Rate limit check
curl -I "https://ihw-archive.example.org/api/v1/observations/"
```

## Implementation Roadmap

Integration with the existing Django project (`IHWApp/`: apps `core` with `managed=False` models, `search` with HTML views). A new `api` app is added; the existing HTML views and models are reused, not changed. No migrations are run against MariaDB.

### Phase 0: Contract first
- [x] Reconcile this document with the real schema (see "Reconciliation" above)
- [x] Create `api/openapi/v1/` skeleton; write `Error`, `Page`, common parameters
- [x] Write schemas + paths for all MVP endpoints (real example data still to add once DB is readable)
- [x] Add CI lint (`redocly lint`; `openapi-spec-validator` deferred to Phase 1)
- [ ] Review/approve spec before writing views

### Phase 1: Core API (MVP)
- [ ] Add `djangorestframework`, `django-filter`, `django-cors-headers`, `schemathesis`, `pyyaml` to `requirements.txt`; add `api` app and `rest_framework` to `INSTALLED_APPS`
- [ ] Mount `path('api/v1/', include('api.urls'))` in `IHWApp/urls.py`
- [ ] Serve bundled spec at `/api/v1/openapi.yaml|json` and Swagger UI/Redoc at `/api/v1/docs/`, `/api/v1/redoc/` (vendored static files)
- [ ] Read-only serializers + viewsets for observations (list, detail, metadata, ephemeris, files) over `IdxMetaCommon`
- [ ] Share query logic with `search.views.SearchResultsView` by extracting it to a common module (date, network, subnet, observer, solar-distance filters, ephemeris `Exists` subquery) so web and API cannot diverge
- [ ] `LimitOffsetPagination` (default 50, max 100), `ordering`
- [ ] Custom exception handler emitting the spec's `Error` schema
- [ ] CORS (GET/OPTIONS only)
- [ ] Contract tests: schemathesis against the spec + a few hand-written golden tests in `api/tests/`

### Phase 2: Extended Features
- [ ] Networks, subnets, observatories, observers endpoints
- [ ] Ephemeris endpoints (reuse `IhwEphemeris`)
- [ ] Statistics endpoints (cached aggregates)
- [ ] FITS header / PDS label endpoints reusing `core.fits_utils` and `core.archive_utils`; 503 `archive_unavailable` when unmounted
- [ ] `fields` and `expand` support; spec parity test for every param

### Phase 3: Hardening
- [ ] Rate limiting (DRF throttles) with `X-RateLimit-*` headers declared in spec
- [ ] Optional API keys
- [ ] Response caching, ETags
- [ ] CSV bulk export (declared as `text/csv` responses in spec)
- [ ] Published client packages generated from spec; `oasdiff` breaking-change gate

### Phase 4: Performance & Monitoring
- [ ] Query optimization and DB indexing (332k+ rows in `idx_meta_common`)
- [ ] API usage analytics, performance monitoring, error tracking

### Definition of done (per endpoint)
1. Defined in the spec with examples
2. Implemented; schemathesis passes with no spec violations
3. Parity with the equivalent web search/detail behavior verified
4. Documented in the rendered docs (automatic from spec)

## Notes

- All timestamps in UTC
- Distances in Astronomical Units (AU) unless noted
- Angles in degrees unless noted
- API is read-only (no POST/PUT/DELETE operations)
- Archive file downloads require archive to be mounted
- Database-only mode: All metadata endpoints work without archive files
