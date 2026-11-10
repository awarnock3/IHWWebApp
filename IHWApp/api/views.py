from pathlib import Path

from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.http import HttpResponse
from rest_framework.generics import ListAPIView, RetrieveAPIView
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
            return Response(
                {'detail': 'Discipline-specific metadata was not found.'},
                status=404,
            )
        return Response(ObservationMetadataSerializer(metadata).data)


class ObservationEphemerisView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        ephemeris = IhwEphemeris.for_date(observation.date_obs)
        if ephemeris is None:
            return Response(
                {'detail': 'Ephemeris data was not found.'},
                status=404,
            )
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
