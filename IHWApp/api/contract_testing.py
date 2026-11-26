import json
from pathlib import Path

import jsonschema_rs

SPEC_PATH = Path(__file__).parent / 'openapi' / 'v1' / 'bundled' / 'openapi.json'


def assert_matches_contract(testcase, url, template, status, headers=None):
    """GET `url` and validate the response against the bundled OpenAPI spec."""
    spec = json.loads(SPEC_PATH.read_text())
    response = testcase.client.get(url, HTTP_HOST='localhost', **(headers or {}))
    testcase.assertEqual(response.status_code, status)

    declared = spec['paths'][template]['get']['responses'][str(status)]
    if '$ref' in declared:
        declared = spec['components']['responses'][declared['$ref'].split('/')[-1]]
    schema = declared['content']['application/json']['schema']
    validator = jsonschema_rs.validator_for({**schema, 'components': spec['components']})
    errors = [str(error) for error in validator.iter_errors(response.json())]
    testcase.assertEqual(errors, [], url)
    return response
