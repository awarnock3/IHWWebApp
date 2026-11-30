#!/usr/bin/env bash
set -euo pipefail

API_BASE_URL="${API_BASE_URL:-http://localhost/ihwapp/api/v1}"
API_BASE_URL="${API_BASE_URL%/}"
OBSERVATION_ID="${OBSERVATION_ID:-349243}"
OBSERVATORY_ID="${OBSERVATORY_ID:-1714}"
FILE_ID="${FILE_ID:-138930}"
EPHEMERIS_DATE="${EPHEMERIS_DATE:-1981-11-26}"
failures=0
skipped=0

if ! command -v curl >/dev/null 2>&1; then
    echo "curl is required" >&2
    exit 1
fi

check_status() {
    local status="$1" optional="$2"
    if [[ "$status" == 200 ]]; then
        echo "HTTP $status: PASS"
    elif [[ "$optional" == "record" && "$status" == 404 ]] ||
         [[ "$optional" == "archive" && ( "$status" == 404 || "$status" == 503 ) ]]; then
        echo "HTTP $status: SKIP (sample record or archive unavailable)"
        skipped=$((skipped + 1))
    else
        echo "HTTP $status: FAIL" >&2
        failures=$((failures + 1))
    fi
}

get() {
    local path="$1" optional="${2:-no}" status
    local url="$API_BASE_URL$path"
    printf "\nGET example:\n  curl '%s'\n" "$url"
    if status=$(curl --silent --show-error --connect-timeout 5 --max-time 60 \
        --output /dev/null --write-out '%{http_code}' "$url"); then
        check_status "$status" "$optional"
    else
        echo "GET failed: $url" >&2
        failures=$((failures + 1))
    fi
}

post() {
    local payload="$1" status
    printf "\nPOST example:\n  printf '%%s\\\\n' '%s' | curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- '%s/evaluate/'\n" \
        "$payload" "$API_BASE_URL"
    if status=$(printf '%s\n' "$payload" | curl --silent --show-error \
        --connect-timeout 5 --max-time 60 --output /dev/null --write-out '%{http_code}' \
        -X POST -H 'Content-Type: application/json' --data-binary @- "$API_BASE_URL/evaluate/"); then
        check_status "$status" no
    else
        echo "POST failed: $API_BASE_URL/evaluate/" >&2
        failures=$((failures + 1))
    fi
}

get '/identity/'
get '/help/'
get '/networks/?limit=5'
get '/subnets/?network=AMAT&limit=5'
get '/observatories/?name=Observatory&limit=5'
get "/observatories/$OBSERVATORY_ID/" record
get '/observers/?name=HOBAN&limit=5'
get '/ephemeris/?start_date=1985-01-01&end_date=1986-12-31&limit=5'
get "/ephemeris/$EPHEMERIS_DATE/" record
get '/stats/summary/'
get '/stats/by-network/'
get '/stats/by-date/?interval=month&start_date=1985-01-01&end_date=1986-12-31'
get '/observations/?network=AMAT&start_date=1985-01-01&end_date=1986-12-31&limit=5'
get '/observations/?min_ra=350&max_ra=10&min_decl=-5&max_decl=5&limit=5'
get '/observations/?astrom_acceptance=A&astrom_min_magnitude=6&astrom_max_magnitude=8&limit=5'
get "/observations/$OBSERVATION_ID/?expand=ephemeris,file" record
get "/observations/$OBSERVATION_ID/metadata/" record
get "/observations/$OBSERVATION_ID/ephemeris/" record
get "/observations/$OBSERVATION_ID/file/" record
get "/observations/$OBSERVATION_ID/fits-header/" archive
get "/observations/$OBSERVATION_ID/pds-label/" archive
get '/files/?filename=halley&file_type=DATA&limit=5'
get "/files/$FILE_ID/" record
get "/files/$FILE_ID/download/" archive
get '/openapi.yaml'
get '/openapi.json'
get '/docs/'
get '/redoc/'

post '{"rule":"GetObservations","parameters":{"network":"AMAT","start_date":"1985-01-01","limit":"5"}}'
post '{"rule":"GetNetworks","parameters":{"limit":"5"}}'
post '{"rule":"GetSubnets","parameters":{"network":"AMAT","limit":"5"}}'
post '{"rule":"GetObservatories","parameters":{"name":"Observatory","limit":"5"}}'
post '{"rule":"GetObservers","parameters":{"name":"HOBAN","limit":"5"}}'
post '{"rule":"GetEphemeris","parameters":{"start_date":"1985-01-01","limit":"5"}}'
post '{"rule":"GetFiles","parameters":{"filename":"halley","file_type":"DATA","limit":"5"}}'

printf '\nResult: %s failures, %s skipped\n' "$failures" "$skipped"
(( failures == 0 ))
