import json
from pathlib import Path

from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.http import HttpResponse
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.exceptions import NotFound
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import IhwEphemeris, get_discipline_metadata
from core.observation_queries import get_observation_queryset
from .serializers import (
    ArchiveFileSerializer,
    EphemerisSerializer,
    ObservationFilterSerializer,
    ObservationMetadataSerializer,
    ObservationSerializer,
    ObservationSummarySerializer,
)


OPENAPI_BUNDLE_DIR = Path(__file__).parent / 'openapi' / 'v1' / 'bundled'


def load_openapi_spec():
    return json.loads((OPENAPI_BUNDLE_DIR / 'openapi.json').read_text())


def documentation_links():
    return {
        'openapi_json': reverse('api:openapi-json'),
        'openapi_yaml': reverse('api:openapi-yaml'),
        'swagger_ui': reverse('api:swagger-docs'),
        'redoc': reverse('api:redoc-docs'),
    }


class IdentityView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        info = load_openapi_spec()['info']
        return Response({
            'name': 'ihw-archive-api',
            'title': info['title'],
            'description': info['summary'],
            'api_version': 'v1',
            'version': info['version'],
            'read_only': True,
            'license': info['license']['name'],
            'documentation': {
                **documentation_links(),
                'help': reverse('api:help'),
            },
        })


class HelpView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        spec = load_openapi_spec()
        links = documentation_links()
        return Response({
            'title': spec['info']['title'],
            'documentation': {
                key: links[key] for key in ('openapi_json', 'swagger_ui', 'redoc')
            },
            'operations': [
                {
                    'method': 'GET',
                    'path': path,
                    'operation_id': item['get']['operationId'],
                    'summary': item['get']['summary'],
                }
                for path, item in spec['paths'].items()
                if 'get' in item
            ],
        })


class ObservationPagination(LimitOffsetPagination):
    default_limit = 50
    max_limit = 100


class ObservationListView(ListAPIView):
    permission_classes = (AllowAny,)
    pagination_class = ObservationPagination
    serializer_class = ObservationSummarySerializer

    def get_queryset(self):
        filters = ObservationFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data
        return get_observation_queryset(
            start_date=values.get('start_date'),
            end_date=values.get('end_date'),
            network_codes=values.get('network'),
            subnet_code=values.get('subnet'),
            observer=values.get('observer'),
            min_solar_distance=values.get('min_solar_distance'),
            max_solar_distance=values.get('max_solar_distance'),
            file_type=values.get('file_type'),
        ).order_by(values['ordering'])


class ObservationDetailView(RetrieveAPIView):
    permission_classes = (AllowAny,)
    serializer_class = ObservationSerializer

    def get_queryset(self):
        return get_observation_queryset()


def get_file_backed_observation(pk):
    return get_object_or_404(get_observation_queryset(), pk=pk)


class ObservationMetadataView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        metadata = get_discipline_metadata(observation)
        if metadata is None:
            raise NotFound('Discipline-specific metadata was not found.')
        return Response(ObservationMetadataSerializer(metadata).data)


class ObservationEphemerisView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        ephemeris = IhwEphemeris.for_date(observation.date_obs)
        if ephemeris is None:
            raise NotFound('Ephemeris data was not found.')
        return Response(EphemerisSerializer(ephemeris).data)


class ObservationFileView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        return Response(ArchiveFileSerializer(observation.idxfileid).data)


def openapi_yaml(request):
    bundle = (OPENAPI_BUNDLE_DIR / 'openapi.yaml').read_bytes()
    return HttpResponse(bundle, content_type='application/yaml')


def openapi_json(request):
    bundle = (OPENAPI_BUNDLE_DIR / 'openapi.json').read_bytes()
    return HttpResponse(bundle, content_type='application/json')


def swagger_docs(request):
    return render(
        request,
        'api/swagger_ui.html',
        {'openapi_url': reverse('api:openapi-json')},
    )


def redoc_docs(request):
    return render(
        request,
        'api/redoc.html',
        {'openapi_url': reverse('api:openapi-json')},
    )
