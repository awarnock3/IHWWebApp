from django.conf import settings
from pathlib import Path
from rest_framework import serializers

from core.archive_utils import (
    find_fits_header_file,
    find_pds_label_file,
    is_archive_available,
)
from core.models import (
    IdxMetaCommon,
    IhwEphemeris,
    IhwFiles,
    IhwNetwork,
    IhwSubnet,
)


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


class ObservationSummarySerializer(serializers.ModelSerializer):
    network = NetworkReferenceSerializer(read_only=True)
    subnet = serializers.SerializerMethodField()
    file_id = serializers.IntegerField(source='idxfileid_id')
    file_type = serializers.CharField(source='idxfileid.type')
    solar_distance = serializers.FloatField(read_only=True, allow_null=True)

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
        )

    def get_subnet(self, observation):
        return SubnetReferenceSerializer(observation.idxfileid.subnet).data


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
        return archive_file.get_relative_path()

    def _find_archive_file(self, archive_file, finder):
        if not is_archive_available():
            return None
        relative_path = archive_file.get_relative_path()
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
