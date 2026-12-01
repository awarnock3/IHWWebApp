import csv
import json
import re
from copy import copy
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path

from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.http import FileResponse, HttpResponse, QueryDict, StreamingHttpResponse
from django.db.models import Count, Max, Min, OuterRef, Prefetch, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control, cache_page
from rest_framework import serializers
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.exceptions import NotFound
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import BaseRenderer, BrowsableAPIRenderer, JSONRenderer
from rest_framework.request import clone_request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.archive_files import open_archive_sidecar, open_catalog_file
from core.fits_utils import (
    format_header_for_display,
    get_header_summary,
    read_fits_header_stream,
)
from core.models import (
    ApxIhwObscodes, IdxMetaCommon, IhwEphemeris, IhwFileFilepath, IhwFiles,
    IhwNetwork, IhwSubnet,
    get_discipline_metadata, get_discipline_metadata_model,
)
from core.observation_queries import filter_position, get_observation_queryset, utf8mb3_compatible
from .exceptions import ArchiveUnavailable
from .serializers import (
    ArchiveFileSerializer,
    EphemerisSerializer,
    FileCatalogSerializer,
    NetworkSerializer,
    ObservatorySerializer,
    ObserverSerializer,
    ObservationFilterSerializer,
    ObservationMetadataSerializer,
    ObservationSerializer,
    ObservationSummarySerializer,
    SubnetSerializer,
)


OPENAPI_BUNDLE_DIR = Path(__file__).parent / 'openapi' / 'v1' / 'bundled'
STATISTICS_CACHE_SECONDS = 24 * 60 * 60


class PlainTextRenderer(BaseRenderer):
    media_type = 'text/plain'
    format = 'txt'
    charset = 'utf-8'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data.encode(self.charset)


class CSVRenderer(BaseRenderer):
    media_type = 'text/csv'
    format = 'csv'
    charset = 'utf-8'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if not isinstance(data, (str, bytes)):
            raise TypeError('CSV responses must be streamed by the observation list view.')
        return data.encode(self.charset) if isinstance(data, str) else data


OBSERVATION_CSV_FIELDS = (
    'id',
    'date_obs',
    'network_code',
    'network_name',
    'subnet_code',
    'subnet_name',
    'observer',
    'syscode',
    'object',
    'net_num',
    'file_id',
    'file_type',
    'solar_distance',
)


def observation_csv_rows(queryset):
    def write_row(row):
        safe_row = tuple(
            "'" + value
            if isinstance(value, str)
            and value.lstrip(' \t\r\n')[:1] in {'=', '+', '-', '@'}
            else value
            for value in row
        )
        output = StringIO(newline='')
        csv.writer(output).writerow(safe_row)
        return output.getvalue()

    yield write_row(OBSERVATION_CSV_FIELDS)
    for observation in queryset.iterator(chunk_size=2000):
        archive_file = observation.idxfileid
        subnet = archive_file.subnet
        yield write_row((
            observation.pk,
            observation.date_obs.isoformat(),
            observation.network.discipline,
            observation.network.name,
            subnet.subnet,
            subnet.subnet_name,
            observation.observer,
            observation.syscode,
            observation.object,
            observation.net_num,
            archive_file.fileid,
            archive_file.type,
            observation.solar_distance,
        ))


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


class InvalidResourceIdView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        raise NotFound('Resource was not found.')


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
                    'method': method.upper(),
                    'path': path,
                    'operation_id': item[method]['operationId'],
                    'summary': item[method]['summary'],
                }
                for path, item in spec['paths'].items()
                for method in ('get', 'post')
                if method in item
            ],
        })


class ObservationPagination(LimitOffsetPagination):
    default_limit = 50
    max_limit = 100


class CatalogParameters(serializers.Serializer):
    limit = serializers.IntegerField(required=False, min_value=1, max_value=100)
    offset = serializers.IntegerField(required=False, min_value=0)
    fields = serializers.CharField(required=False, allow_blank=True)


class SubnetParameters(CatalogParameters):
    network = serializers.CharField(required=False, allow_blank=True)
    validate_network = ObservationFilterSerializer.validate_network


class FileParameters(CatalogParameters):
    file_id = serializers.IntegerField(required=False, min_value=1)
    filename = serializers.CharField(required=False, max_length=64)
    file_type = serializers.CharField(required=False, max_length=16)
    network = serializers.CharField(required=False, max_length=80)
    subnet = serializers.CharField(required=False, max_length=16)
    validate_network = ObservationFilterSerializer.validate_network


class ObservatoryParameters(CatalogParameters):
    name = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    search = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)


class ObserverParameters(CatalogParameters):
    name = serializers.CharField(required=False, allow_blank=True, max_length=64, trim_whitespace=False)
    search = serializers.CharField(required=False, allow_blank=True, max_length=64, trim_whitespace=False)


class DateRangeParameters(serializers.Serializer):
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)

    def to_internal_value(self, data):
        for field in ('start_date', 'end_date'):
            if field in data and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', data[field]):
                raise serializers.ValidationError({field: 'Use the YYYY-MM-DD date format.'})
        return super().to_internal_value(data)

    def validate(self, attrs):
        start = attrs.get('start_date')
        end = attrs.get('end_date')
        if start is not None and end is not None and start > end:
            raise serializers.ValidationError({'end_date': 'Must be on or after start_date.'})
        return attrs


class EphemerisParameters(CatalogParameters, DateRangeParameters):
    comet = serializers.ChoiceField(choices=('Halley', 'Crommelin', 'GZ'), default='Halley')

    def to_internal_value(self, data):
        if 'comet' in data and not data['comet']:
            raise serializers.ValidationError({'comet': 'Select a valid comet.'})
        return super().to_internal_value(data)


class StatisticsDateParameters(DateRangeParameters):
    interval = serializers.ChoiceField(choices=('day', 'week', 'month'), default='month')

    def to_internal_value(self, data):
        if 'interval' in data and not data['interval']:
            raise serializers.ValidationError({'interval': 'Select a valid interval.'})
        return super().to_internal_value(data)


class CatalogListView(ListAPIView):
    permission_classes = (AllowAny,)
    pagination_class = ObservationPagination
    parameter_class = CatalogParameters

    def list(self, request, *args, **kwargs):
        parameters = self.parameter_class(data=request.query_params)
        parameters.is_valid(raise_exception=True)
        self.parameters = parameters.validated_data
        requested = self.parameters.get('fields')
        self.requested_fields = None
        if requested is not None:
            names = {name.strip() for name in requested.split(',')}
            allowed = set(self.serializer_class().fields)
            if not names or '' in names or names - allowed:
                raise serializers.ValidationError({'fields': 'Unknown or empty field name.'})
            self.requested_fields = names | ({'id'} if 'id' in allowed else set())
        return super().list(request, *args, **kwargs)

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if self.requested_fields is not None:
            item = serializer.child if serializer.many else serializer
            for name in set(item.fields) - self.requested_fields:
                item.fields.pop(name)
        return serializer


def catalog_files():
    return IhwFiles.objects.exclude(type__iexact='DOCUMENT').select_related('subnet').prefetch_related(
        Prefetch('ihwfilefilepath_set', queryset=IhwFileFilepath.objects.select_related('filepathid')),
    )


class FileListView(CatalogListView):
    serializer_class = FileCatalogSerializer
    parameter_class = FileParameters

    def get_queryset(self):
        queryset = catalog_files().order_by('fileid')
        for parameter, lookup in (
            ('file_id', 'fileid'), ('filename', 'filename__icontains'),
            ('file_type', 'type__iexact'), ('subnet', 'subnet__subnet__iexact'),
        ):
            if parameter in self.parameters:
                if parameter == 'subnet' and not utf8mb3_compatible(self.parameters[parameter]):
                    return queryset.none()
                queryset = queryset.filter(**{lookup: self.parameters[parameter]})
        if 'network' in self.parameters:
            codes = [code for code in self.parameters['network'] if utf8mb3_compatible(code)]
            queryset = queryset.filter(subnet__discipline__discipline__in=codes)
        return queryset


class FileDetailView(RetrieveAPIView):
    permission_classes = (AllowAny,)
    serializer_class = FileCatalogSerializer

    def get_queryset(self):
        return catalog_files()


class BinaryRenderer(BaseRenderer):
    media_type = 'application/octet-stream'
    format = 'binary'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        raise TypeError('Binary responses must be streamed.')


class FileDownloadView(APIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer, BinaryRenderer)

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        self.request.accepted_renderer = JSONRenderer()
        self.request.accepted_media_type = 'application/json'
        return response

    def get(self, request, pk):
        archive_file = get_object_or_404(catalog_files(), pk=pk)
        availability, opened = open_catalog_file(archive_file)
        if availability == 'missing':
            raise NotFound('Archive file was not found.')
        if opened is None:
            raise ArchiveUnavailable()
        return FileResponse(opened, as_attachment=True, filename=archive_file.filename,
                            content_type='application/octet-stream')


class NetworkListView(CatalogListView):
    serializer_class = NetworkSerializer

    def get_queryset(self):
        counts = (
            IdxMetaCommon.objects.filter(
                network_id=OuterRef('pk'), idxfileid__isnull=False,
            ).order_by().values('network_id').annotate(total=Count('id')).values('total')
        )
        return IhwNetwork.objects.annotate(
            subnet_count=Count('ihwsubnet'),
            observation_count=Coalesce(Subquery(counts), Value(0)),
        ).order_by('discipline', 'id')


class SubnetListView(CatalogListView):
    serializer_class = SubnetSerializer
    parameter_class = SubnetParameters

    def get_queryset(self):
        queryset = IhwSubnet.objects.select_related('discipline').annotate(
            observation_count=Count('ihwfiles__idxmetacommon'),
        ).order_by('subnet', 'id')
        if 'network' in self.parameters:
            codes = [code for code in self.parameters['network'] if utf8mb3_compatible(code)]
            queryset = queryset.filter(discipline__discipline__in=codes)
        return queryset


class ObservatoryListView(CatalogListView):
    serializer_class = ObservatorySerializer
    parameter_class = ObservatoryParameters

    def get_queryset(self):
        queryset = ApxIhwObscodes.objects.order_by('system', 'id')
        name = self.parameters.get('name')
        if name:
            if not utf8mb3_compatible(name):
                return queryset.none()
            queryset = queryset.filter(observatory__icontains=name)
        search = self.parameters.get('search')
        if search:
            if not utf8mb3_compatible(search):
                return queryset.none()
            queryset = queryset.filter(
                Q(system__icontains=search) | Q(observatory__icontains=search)
                | Q(location__icontains=search) | Q(instrument__icontains=search)
            )
        return queryset


class ObservatoryDetailView(RetrieveAPIView):
    permission_classes = (AllowAny,)
    queryset = ApxIhwObscodes.objects.all()
    serializer_class = ObservatorySerializer


class ObserverListView(CatalogListView):
    serializer_class = ObserverSerializer
    parameter_class = ObserverParameters

    def get_queryset(self):
        queryset = IdxMetaCommon.objects.filter(idxfileid__isnull=False)
        name = self.parameters.get('name')
        if name:
            queryset = queryset.filter(observer__icontains=name)
        search = self.parameters.get('search')
        if search:
            queryset = queryset.filter(observer__icontains=search)
        return queryset.order_by().values('observer').annotate(
            observation_count=Count('id'), first=Min('date_obs'), last=Max('date_obs'),
        ).order_by('observer')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['observer_networks'] = getattr(self, 'observer_networks', {})
        return context

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        names = [row['observer'] for row in page]
        networks = IdxMetaCommon.objects.filter(
            idxfileid__isnull=False, observer__in=names,
        ).order_by().values(
            'observer', 'network_id', 'network__discipline', 'network__name',
        ).distinct()
        self.observer_networks = {}
        for row in networks:
            self.observer_networks.setdefault(row['observer'], []).append({
                'id': row['network_id'],
                'code': row['network__discipline'],
                'name': row['network__name'],
            })
        for items in self.observer_networks.values():
            items.sort(key=lambda network: (network['code'], network['id']))
        return page


class EphemerisListView(CatalogListView):
    serializer_class = EphemerisSerializer
    parameter_class = EphemerisParameters

    def get_queryset(self):
        queryset = IhwEphemeris.objects.filter(comet=self.parameters['comet'])
        if 'start_date' in self.parameters:
            queryset = queryset.filter(date__gte=self.parameters['start_date'])
        if 'end_date' in self.parameters:
            queryset = queryset.filter(date__lte=self.parameters['end_date'])
        return queryset.order_by('date', 'hour', 'pk')


class EphemerisDateView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, date_string):
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', date_string):
            raise NotFound('Ephemeris data was not found.')
        try:
            requested_date = date.fromisoformat(date_string)
        except ValueError:
            raise NotFound('Ephemeris data was not found.')
        rows = IhwEphemeris.objects.filter(date=requested_date).order_by('hour', 'pk')
        if not rows.exists():
            raise NotFound('Ephemeris data was not found.')
        return Response(EphemerisSerializer(rows, many=True).data)


def statistics_date(value):
    if isinstance(value, datetime):
        value = value.date()
    return value.isoformat() if value is not None else None


def network_statistics():
    observations = IdxMetaCommon.objects.filter(idxfileid__isnull=False).order_by().values(
        'network_id',
    ).annotate(
        observation_count=Count('id'),
        observer_count=Count('observer', distinct=True),
        first=Min('date_obs'),
        last=Max('date_obs'),
    )
    observation_counts = {row['network_id']: row for row in observations}
    files = IhwFiles.objects.order_by().values('subnet__discipline_id').annotate(
        file_count=Count('digest', distinct=True),
    )
    file_counts = {row['subnet__discipline_id']: row['file_count'] for row in files}
    result = []
    for network in IhwNetwork.objects.order_by('discipline', 'id'):
        values = observation_counts.get(network.id, {})
        result.append({
            'network': {'id': network.id, 'code': network.discipline, 'name': network.name},
            'observation_count': values.get('observation_count', 0),
            'file_count': file_counts.get(network.id, 0),
            'observer_count': values.get('observer_count', 0),
            'date_range': {
                'first': statistics_date(values.get('first')),
                'last': statistics_date(values.get('last')),
            },
        })
    return result


@method_decorator(cache_page(STATISTICS_CACHE_SECONDS), name='dispatch')
class StatisticsSummaryView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        observations = IdxMetaCommon.objects.filter(idxfileid__isnull=False)
        totals = observations.aggregate(
            total=Count('id'), observers=Count('observer', distinct=True),
            first=Min('date_obs'), last=Max('date_obs'),
        )
        peak = observations.order_by().annotate(day=TruncDate('date_obs', tzinfo=timezone.utc)).values(
            'day',
        ).annotate(total=Count('id')).order_by('-total', 'day').first()
        perihelion = IhwEphemeris.objects.filter(comet='Halley', r__isnull=False).order_by(
            'r', 'date', 'pk',
        ).values_list('date', flat=True).first()
        networks = network_statistics()
        return Response({
            'total_observations': totals['total'],
            'total_files': IhwFiles.objects.aggregate(total=Count('digest', distinct=True))['total'],
            'networks': len(networks),
            'subnets': IhwSubnet.objects.count(),
            'observers': totals['observers'],
            'observatories': ApxIhwObscodes.objects.count(),
            'date_range': {
                'first': statistics_date(totals['first']),
                'last': statistics_date(totals['last']),
            },
            'perihelion_date': statistics_date(perihelion),
            'peak_observation_date': statistics_date(peak['day']) if peak else None,
            'observations_by_network': {
                row['network']['code']: row['observation_count'] for row in networks
            },
        })


@method_decorator(cache_page(STATISTICS_CACHE_SECONDS), name='dispatch')
class StatisticsNetworkView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        return Response({'networks': network_statistics()})


@method_decorator(cache_page(STATISTICS_CACHE_SECONDS), name='dispatch')
class StatisticsDateView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        parameters = StatisticsDateParameters(data=request.query_params)
        parameters.is_valid(raise_exception=True)
        values = parameters.validated_data
        observations = IdxMetaCommon.objects.filter(idxfileid__isnull=False)
        if 'start_date' in values:
            observations = observations.filter(date_obs__date__gte=values['start_date'])
        if 'end_date' in values:
            observations = observations.filter(date_obs__date__lte=values['end_date'])
        interval = values['interval']
        truncation = {'day': TruncDate, 'week': TruncWeek, 'month': TruncMonth}[interval]
        rows = observations.order_by().annotate(
            period=truncation('date_obs', tzinfo=timezone.utc),
        ).values('period').annotate(
            observation_count=Count('id'), networks_active=Count('network_id', distinct=True),
        ).order_by('period')
        return Response({
            'interval': interval,
            'data': [{
                'date': statistics_date(row['period']),
                'observation_count': row['observation_count'],
                'networks_active': row['networks_active'],
            } for row in rows],
        })


class ObservationSelectionMixin:
    expansion_fields = {'metadata', 'ephemeris', 'file'}

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        item = serializer.child if isinstance(serializer, serializers.ListSerializer) else serializer
        allowed = set(item.fields)
        requested = self.request.query_params.get('fields')
        selected = None
        if requested is not None:
            selected = {name.strip() for name in requested.split(',')}
            if '' in selected or selected - allowed:
                raise serializers.ValidationError({'fields': 'Unknown or empty field name.'})
            selected.add('id')

        requested_expansion = self.request.query_params.get('expand')
        expanded = set()
        if requested_expansion is not None:
            expanded = {name.strip() for name in requested_expansion.split(',')}
            if '' in expanded or expanded - self.expansion_fields:
                raise serializers.ValidationError({'expand': 'Unknown or empty relation name.'})

        for name in allowed:
            if (selected is not None and name not in selected) or (
                name in self.expansion_fields and name not in expanded
            ):
                item.fields.pop(name)

        if isinstance(serializer, serializers.ListSerializer):
            observations = serializer.instance
            if observations and 'metadata' in item.fields:
                groups = {}
                for observation in observations:
                    model = get_discipline_metadata_model(observation)
                    if model is not None:
                        groups.setdefault(model, []).append(observation.pk)
                metadata = {}
                for model, ids in groups.items():
                    for row in model.objects.filter(meta_common_id__in=ids):
                        if row.meta_common_id in metadata:
                            raise model.MultipleObjectsReturned(
                                'Multiple metadata rows found for an observation.'
                            )
                        metadata[row.meta_common_id] = row
                item.context['expanded_metadata'] = metadata
            if observations and 'ephemeris' in item.fields:
                dates = {observation.date_obs.date() for observation in observations}
                ephemerides = {}
                rows = IhwEphemeris.objects.filter(date__in=dates, comet='Halley')
                values = getattr(self, 'observation_filters', {})
                rows = filter_position(
                    rows, values.get('min_ra'), values.get('max_ra'),
                    values.get('min_decl'), values.get('max_decl'),
                )
                for row in rows.order_by('pk'):
                    ephemerides.setdefault(row.date, row)
                item.context['expanded_ephemeris'] = ephemerides
            if observations and 'file' in item.fields:
                file_ids = {observation.idxfileid_id for observation in observations}
                paths = {}
                links = IhwFileFilepath.objects.filter(fileid_id__in=file_ids).order_by(
                    'fileid_id', 'filepathid_id',
                ).values_list('fileid_id', 'filepathid__dirpath', 'fileid__filename')
                for file_id, directory, filename in links:
                    paths.setdefault(file_id, f'{directory}/{filename}')
                item.context['expanded_file_paths'] = paths
        return serializer


class ObservationListView(ObservationSelectionMixin, ListAPIView):
    permission_classes = (AllowAny,)
    pagination_class = ObservationPagination
    serializer_class = ObservationSummarySerializer
    renderer_classes = (JSONRenderer, BrowsableAPIRenderer, CSVRenderer)

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if isinstance(getattr(self.request, 'accepted_renderer', None), CSVRenderer):
            self.request.accepted_renderer = JSONRenderer()
            self.request.accepted_media_type = 'application/json'
        return response

    def list(self, request, *args, **kwargs):
        if request.accepted_renderer.format != 'csv':
            return super().list(request, *args, **kwargs)
        for field in ('fields', 'expand'):
            if field in request.query_params:
                raise serializers.ValidationError({
                    field: 'CSV exports use the fixed columns documented by the API.',
                })
        queryset = self.filter_queryset(self.get_queryset())
        response = StreamingHttpResponse(
            observation_csv_rows(queryset),
            content_type='text/csv; charset=utf-8',
        )
        response['Content-Disposition'] = 'attachment; filename="observations.csv"'
        return response

    def get_queryset(self):
        filters = ObservationFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data
        self.observation_filters = values
        return get_observation_queryset(
            start_date=values.get('start_date'),
            end_date=values.get('end_date'),
            network_codes=values.get('network'),
            subnet_code=values.get('subnet'),
            observer=values.get('observer'),
            min_solar_distance=values.get('min_solar_distance'),
            max_solar_distance=values.get('max_solar_distance'),
            file_type=values.get('file_type'),
            syscode=values.get('syscode'),
            object_name=values.get('object'),
            net_num=values.get('net_num'),
            file_id=values.get('file_id'),
            filename=values.get('filename'),
            min_ra=values.get('min_ra'),
            max_ra=values.get('max_ra'),
            min_decl=values.get('min_decl'),
            max_decl=values.get('max_decl'),
            astrom_filters={
                name.removeprefix('astrom_'): value
                for name, value in values.items() if name.startswith('astrom_')
            },
            amateur_filters={
                name: value for name, value in values.items()
                if name.startswith(('amvis_', 'amdr_', 'ampg_', 'amsp_'))
            },
            spectral_filters={
                name: value for name, value in values.items()
                if name.startswith(('irim_', 'irph_', 'irsp_', 'spectra_'))
            },
            photometry_filters={
                name: value for name, value in values.items()
                if name.startswith(('pflx_', 'pmag_', 'ppol_', 'psto_'))
            },
            imaging_filters={
                name: value for name, value in values.items()
                if name.startswith(('lspn_', 'nnsn_'))
            },
            meteor_filters={
                name: value for name, value in values.items()
                if name.startswith(('msnrdr_', 'msnvis_'))
            },
            radio_filters={
                name: value for name, value in values.items()
                if name.startswith(('rscn_', 'rsoc_', 'rsoh_', 'rsrdr_', 'rssl_', 'rsuv_'))
            },
        ).order_by(values['ordering'])


class EvaluateView(APIView):
    permission_classes = (AllowAny,)
    parser_classes = (JSONParser,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        rules = {
            'GetObservations': (ObservationListView, ObservationFilterSerializer),
            'GetNetworks': (NetworkListView, CatalogParameters),
            'GetSubnets': (SubnetListView, SubnetParameters),
            'GetObservatories': (ObservatoryListView, ObservatoryParameters),
            'GetObservers': (ObserverListView, ObserverParameters),
            'GetEphemeris': (EphemerisListView, EphemerisParameters),
            'GetFiles': (FileListView, FileParameters),
        }
        data = request.data
        if not isinstance(data, dict) or set(data) != {'rule', 'parameters'}:
            raise serializers.ValidationError('Expected rule and parameters.')
        rule = data['rule']
        if not isinstance(rule, str) or rule not in rules:
            raise serializers.ValidationError({'rule': 'Unknown rule.'})
        parameters = data['parameters']
        view_class, parameter_class = rules[rule]
        if not isinstance(parameters, dict):
            raise serializers.ValidationError({'parameters': 'Expected an object.'})
        allowed_parameters = set(parameter_class().fields)
        if rule == 'GetObservations':
            allowed_parameters.update(('fields', 'expand'))
        if set(parameters) - allowed_parameters:
            raise serializers.ValidationError({'parameters': 'Unknown parameter.'})
        if any(not isinstance(value, str) for value in parameters.values()):
            raise serializers.ValidationError({'parameters': 'Parameter values must be strings.'})

        query = QueryDict('', mutable=True)
        query.update(parameters)
        list_request = clone_request(request, 'GET')
        list_request._request = copy(request._request)
        list_request._request.method = 'GET'
        list_request._request.GET = query
        list_request._request.META = request._request.META.copy()
        list_request._request.META['QUERY_STRING'] = query.urlencode()
        list_request.accepted_renderer = JSONRenderer()
        list_request.accepted_media_type = 'application/json'
        view = view_class()
        view.request = list_request
        view.args = ()
        view.kwargs = {}
        view.format_kwarg = None
        results = view.list(list_request).data['results']
        return Response({
            'rule': rule,
            'status': 'success',
            'count': str(len(results)),
            'params': parameters,
            'items': results,
        })


class ObservationDetailView(ObservationSelectionMixin, RetrieveAPIView):
    permission_classes = (AllowAny,)
    serializer_class = ObservationSerializer

    def get_queryset(self):
        return get_observation_queryset()


def get_file_backed_observation(pk):
    return get_object_or_404(get_observation_queryset(), pk=pk)


def get_observation_archive_sidecar(observation, extensions, description):
    status, opened, filename = open_archive_sidecar(
        observation.idxfileid, observation.idxfileid.get_relative_path(), extensions,
    )
    if status == 'unknown':
        raise ArchiveUnavailable()
    if status == 'missing':
        raise NotFound(f'{description} file was not found.')
    return opened, filename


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


class ArchiveSidecarView(APIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer, PlainTextRenderer)

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        self.request.accepted_renderer = JSONRenderer()
        self.request.accepted_media_type = 'application/json'
        return response


class ObservationFitsHeaderView(ArchiveSidecarView):
    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        fits_file, filename = get_observation_archive_sidecar(
            observation,
            ('.fit', '.fits', '.hdr'),
            'FITS header',
        )
        try:
            with fits_file:
                cards = read_fits_header_stream(fits_file)
        except (OSError, ValueError) as exc:
            raise ArchiveUnavailable('FITS header file could not be read.') from exc

        if request.accepted_renderer.format == 'txt':
            return Response('\n'.join(cards), content_type='text/plain')

        return Response({
            'observation_id': observation.pk,
            'file': filename,
            'total_cards': len(cards),
            'cards': format_header_for_display(cards),
            'summary': get_header_summary(cards),
        })


class ObservationPdsLabelView(ArchiveSidecarView):
    def get(self, request, pk):
        observation = get_file_backed_observation(pk)
        label_file, filename = get_observation_archive_sidecar(
            observation,
            ('.lbl',),
            'PDS label',
        )
        try:
            with label_file:
                label_text = label_file.read().decode('ascii', errors='replace')
        except OSError as exc:
            raise ArchiveUnavailable('PDS label file could not be read.') from exc

        if request.accepted_renderer.format == 'txt':
            return Response(label_text, content_type='text/plain')

        return Response({
            'observation_id': observation.pk,
            'file': filename,
            'total_lines': len(label_text.splitlines()),
            'text': label_text,
        })


@cache_control(public=True, max_age=3600)
def openapi_yaml(request):
    bundle = (OPENAPI_BUNDLE_DIR / 'openapi.yaml').read_bytes()
    return HttpResponse(bundle, content_type='application/yaml')


@cache_control(public=True, max_age=3600)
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
