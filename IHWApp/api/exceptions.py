from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler as rest_framework_exception_handler


class ArchiveUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = 'Archive files are not available.'
    default_code = 'archive_unavailable'


def _format_error_message(detail):
    if isinstance(detail, dict):
        return '; '.join(
            f'{key}: {_format_error_message(value)}'
            for key, value in detail.items()
        )
    if isinstance(detail, (list, tuple)):
        return '; '.join(_format_error_message(item) for item in detail)
    return str(detail)


def api_exception_handler(exc, context):
    response = rest_framework_exception_handler(exc, context)
    if response is None:
        return None

    error_codes = {
        status.HTTP_400_BAD_REQUEST: 'invalid_parameter',
        status.HTTP_404_NOT_FOUND: 'not_found',
        status.HTTP_429_TOO_MANY_REQUESTS: 'rate_limited',
        status.HTTP_503_SERVICE_UNAVAILABLE: 'archive_unavailable',
    }
    response.data = {
        'error': {
            'code': error_codes.get(response.status_code, 'internal_error'),
            'message': _format_error_message(response.data),
            'status': response.status_code,
        },
    }
    return response
