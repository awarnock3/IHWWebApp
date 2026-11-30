from django.conf import settings
from django.urls import reverse
from pathlib import Path
import math
import re
from rest_framework import serializers

from core.archive_utils import (
    find_fits_header_file,
    find_pds_label_file,
    is_archive_available,
)
from core.archive_files import open_catalog_file
from core.models import (
    ApxIhwObscodes,
    IdxMetaCommon,
    IhwEphemeris,
    IhwFiles,
    IhwNetwork,
    IhwSubnet,
    get_discipline_metadata,
    get_subnet_metadata_model,
)


class ObservationFilterSerializer(serializers.Serializer):
    limit = serializers.IntegerField(required=False, min_value=1, max_value=100)
    offset = serializers.IntegerField(required=False, min_value=0)
    ordering = serializers.ChoiceField(
        choices=('date_obs', '-date_obs', 'observer', '-observer'),
        default='-date_obs',
    )
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    network = serializers.CharField(required=False)
    subnet = serializers.CharField(required=False, max_length=16)
    observer = serializers.CharField(required=False, max_length=64)
    min_solar_distance = serializers.FloatField(required=False, min_value=0)
    max_solar_distance = serializers.FloatField(required=False, min_value=0)
    file_type = serializers.CharField(required=False, max_length=16)
    syscode = serializers.CharField(required=False, max_length=8)
    object = serializers.CharField(required=False, max_length=24)
    net_num = serializers.IntegerField(required=False)
    file_id = serializers.IntegerField(required=False, min_value=1)
    filename = serializers.CharField(required=False, max_length=64)
    min_ra = serializers.FloatField(required=False, min_value=0, max_value=360)
    max_ra = serializers.FloatField(required=False, min_value=0, max_value=360)
    min_decl = serializers.FloatField(required=False, min_value=-90, max_value=90)
    max_decl = serializers.FloatField(required=False, min_value=-90, max_value=90)
    astrom_min_ra = serializers.FloatField(required=False, min_value=0, max_value=360)
    astrom_max_ra = serializers.FloatField(required=False, min_value=0, max_value=360)
    astrom_min_decl = serializers.FloatField(required=False, min_value=-90, max_value=90)
    astrom_max_decl = serializers.FloatField(required=False, min_value=-90, max_value=90)
    astrom_min_magnitude = serializers.FloatField(required=False)
    astrom_max_magnitude = serializers.FloatField(required=False)
    astrom_acceptance = serializers.ChoiceField(required=False, choices=('A', 'D'))
    astrom_image_quality = serializers.CharField(required=False, max_length=1)

    def to_internal_value(self, data):
        for field in ('start_date', 'end_date'):
            if field in data and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', data[field]):
                raise serializers.ValidationError({field: 'Use the YYYY-MM-DD date format.'})
        return super().to_internal_value(data)

    def validate_network(self, value):
        parts = [part.strip() for part in value.split(',')]
        if not parts or any(not part for part in parts):
            raise serializers.ValidationError(
                'Enter one or more comma-separated network codes.',
            )
        if any(len(part) > 8 for part in parts):
            raise serializers.ValidationError(
                'Network codes must be 8 characters or fewer.',
            )
        return [part.upper() for part in parts]

    def validate(self, attrs):
        for field in (
            'min_ra', 'max_ra', 'min_decl', 'max_decl',
            'astrom_min_ra', 'astrom_max_ra', 'astrom_min_decl', 'astrom_max_decl',
            'astrom_min_magnitude', 'astrom_max_magnitude',
        ):
            if field in attrs and not math.isfinite(attrs[field]):
                raise serializers.ValidationError({field: 'Must be a finite number.'})
        for field in ('min_ra', 'max_ra', 'astrom_min_ra', 'astrom_max_ra'):
            if attrs.get(field) == 360:
                raise serializers.ValidationError({field: 'Must be less than 360 degrees.'})
        for minimum, maximum in (
            ('min_decl', 'max_decl'), ('astrom_min_decl', 'astrom_max_decl'),
            ('astrom_min_magnitude', 'astrom_max_magnitude'),
        ):
            if minimum in attrs and maximum in attrs and attrs[minimum] > attrs[maximum]:
                raise serializers.ValidationError({maximum: f'Must be at least {minimum}.'})
        start_date = attrs.get('start_date')
        end_date = attrs.get('end_date')
        if start_date is not None and end_date is not None and start_date > end_date:
            raise serializers.ValidationError({
                'end_date': 'Must be on or after start_date.',
            })

        minimum = attrs.get('min_solar_distance')
        maximum = attrs.get('max_solar_distance')
        if minimum is not None and maximum is not None and minimum > maximum:
            raise serializers.ValidationError({
                'max_solar_distance': 'Must be greater than or equal to min_solar_distance.',
            })
        return attrs


class NetworkReferenceSerializer(serializers.ModelSerializer):
    code = serializers.CharField(source='discipline')

    class Meta:
        model = IhwNetwork
        fields = ('id', 'code', 'name')


class SubnetReferenceSerializer(serializers.ModelSerializer):
    code = serializers.CharField(source='subnet')
    name = serializers.CharField(source='subnet_name', allow_null=True)

    class Meta:
        model = IhwSubnet
        fields = ('code', 'name')


class NetworkSerializer(NetworkReferenceSerializer):
    subnet_count = serializers.IntegerField(read_only=True)
    observation_count = serializers.IntegerField(read_only=True)

    class Meta(NetworkReferenceSerializer.Meta):
        fields = NetworkReferenceSerializer.Meta.fields + ('subnet_count', 'observation_count')


class SubnetSerializer(serializers.ModelSerializer):
    code = serializers.CharField(source='subnet')
    name = serializers.CharField(source='subnet_name', allow_null=True)
    network = NetworkReferenceSerializer(source='discipline')
    observation_count = serializers.IntegerField(read_only=True)
    has_metadata_table = serializers.SerializerMethodField()
    metadata_table = serializers.SerializerMethodField()

    class Meta:
        model = IhwSubnet
        fields = ('id', 'code', 'name', 'network', 'observation_count',
                  'has_metadata_table', 'metadata_table')

    def get_has_metadata_table(self, subnet):
        return get_subnet_metadata_model(subnet.subnet) is not None

    def get_metadata_table(self, subnet):
        model = get_subnet_metadata_model(subnet.subnet)
        return model._meta.db_table if model else None


class ObservatorySerializer(serializers.ModelSerializer):
    longitude = serializers.FloatField(source='lon', allow_null=True)
    latitude = serializers.FloatField(source='lat', allow_null=True)

    class Meta:
        model = ApxIhwObscodes
        fields = ('id', 'system', 'observatory', 'location', 'instrument',
                  'longitude', 'latitude', 'subdiscipline', 'telescope', 'aperture')


class ObserverSerializer(serializers.Serializer):
    name = serializers.CharField(source='observer')
    observation_count = serializers.IntegerField()
    networks = serializers.SerializerMethodField()
    date_range = serializers.SerializerMethodField()

    def get_networks(self, observer):
        return self.context['observer_networks'].get(observer['observer'], [])

    def get_date_range(self, observer):
        return {
            'first': observer['first'].date().isoformat() if observer['first'] else None,
            'last': observer['last'].date().isoformat() if observer['last'] else None,
        }


class ObservationSummarySerializer(serializers.ModelSerializer):
    network = NetworkReferenceSerializer(read_only=True)
    subnet = serializers.SerializerMethodField()
    file_id = serializers.IntegerField(source='idxfileid_id')
    file_type = serializers.CharField(source='idxfileid.type')
    solar_distance = serializers.FloatField(read_only=True, allow_null=True)
    metadata = serializers.SerializerMethodField()
    ephemeris = serializers.SerializerMethodField()
    file = serializers.SerializerMethodField()

    class Meta:
        model = IdxMetaCommon
        fields = (
            'id',
            'date_obs',
            'network',
            'subnet',
            'observer',
            'syscode',
            'object',
            'net_num',
            'file_id',
            'file_type',
            'solar_distance',
            'metadata',
            'ephemeris',
            'file',
        )

    def get_subnet(self, observation):
        return SubnetReferenceSerializer(observation.idxfileid.subnet).data

    def get_metadata(self, observation):
        if 'expanded_metadata' in self.context:
            metadata = self.context['expanded_metadata'].get(observation.pk)
        else:
            metadata = get_discipline_metadata(observation)
        return ObservationMetadataSerializer(metadata).data if metadata is not None else None

    def get_ephemeris(self, observation):
        if 'expanded_ephemeris' in self.context:
            ephemeris = self.context['expanded_ephemeris'].get(observation.date_obs.date())
        else:
            ephemeris = IhwEphemeris.for_date(observation.date_obs)
        return EphemerisSerializer(ephemeris).data if ephemeris is not None else None

    def get_file(self, observation):
        return ArchiveFileSerializer(observation.idxfileid, context=self.context).data


class ObservationSerializer(ObservationSummarySerializer):
    class Meta(ObservationSummarySerializer.Meta):
        fields = ObservationSummarySerializer.Meta.fields + ('note', 'linenum')


class ObservationMetadataSerializer(serializers.Serializer):
    observation_id = serializers.IntegerField(source='meta_common_id')
    table = serializers.SerializerMethodField()
    fields = serializers.SerializerMethodField(method_name='get_metadata_fields')

    def get_table(self, metadata):
        return metadata._meta.db_table

    def get_metadata_fields(self, metadata):
        values = {}
        for field in metadata._meta.concrete_fields:
            if field.column in {'id', 'meta_common_id'}:
                continue
            values[field.column] = getattr(metadata, field.attname)
        return values


class EphemerisSerializer(serializers.ModelSerializer):
    class Meta:
        model = IhwEphemeris
        fields = (
            'date',
            'comet',
            'hour',
            'jday',
            'ra',
            'decl',
            'delta',
            'deldot',
            'r',
            'rdot',
            'theta',
            'beta',
            'moon',
            'psang',
            'psamv',
        )


class ArchiveFileSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source='fileid')
    filesize_bytes = serializers.IntegerField(source='filesize')
    path = serializers.SerializerMethodField()
    archive_available = serializers.SerializerMethodField()
    has_fits_header = serializers.SerializerMethodField()
    has_pds_label = serializers.SerializerMethodField()

    class Meta:
        model = IhwFiles
        fields = (
            'id',
            'filename',
            'type',
            'arch_ver',
            'filesize_bytes',
            'digest',
            'path',
            'archive_available',
            'has_fits_header',
            'has_pds_label',
        )

    def get_path(self, archive_file):
        if 'expanded_file_paths' in self.context:
            return self.context['expanded_file_paths'].get(archive_file.pk)
        return archive_file.get_relative_path()

    def _find_archive_file(self, archive_file, finder):
        if not is_archive_available():
            return None
        relative_path = self.get_path(archive_file)
        if not relative_path:
            return False

        base_path = Path(settings.IHW_ARCHIVE_ROOT) / relative_path
        return finder(str(base_path.with_suffix(''))) is not None

    def get_archive_available(self, archive_file):
        return is_archive_available()

    def get_has_fits_header(self, archive_file):
        return self._find_archive_file(archive_file, find_fits_header_file)

    def get_has_pds_label(self, archive_file):
        return self._find_archive_file(archive_file, find_pds_label_file)


class FileCatalogSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source='fileid')
    filesize_bytes = serializers.IntegerField(source='filesize')
    subnet = serializers.CharField(source='subnet.subnet')
    availability = serializers.SerializerMethodField()
    download = serializers.SerializerMethodField()

    class Meta:
        model = IhwFiles
        fields = ('id', 'filename', 'type', 'arch_ver', 'filesize_bytes', 'digest',
                  'subnet', 'availability', 'download')

    def _availability(self, archive_file):
        if not hasattr(archive_file, '_catalog_availability'):
            status, opened = open_catalog_file(archive_file)
            if opened is not None:
                opened.close()
            archive_file._catalog_availability = status
        return archive_file._catalog_availability

    def get_availability(self, archive_file):
        return self._availability(archive_file)

    def get_download(self, archive_file):
        if self._availability(archive_file) == 'available':
            return reverse('api:file-download', kwargs={'pk': archive_file.pk})
        return None
