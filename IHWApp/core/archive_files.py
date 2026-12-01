import errno
import logging
import os
import stat
from pathlib import PurePosixPath

from django.conf import settings


logger = logging.getLogger(__name__)


def _open_regular_file(root_fd, directory, filename, file_id):
    components = directory.split('/') if directory else []
    if (
        filename in ('', '.', '..') or '/' in filename or '\x00' in filename
        or any(part in ('', '.', '..') or '\x00' in part for part in components)
    ):
        logger.warning('Invalid catalog path for file %s.', file_id)
        return 'unknown', None

    current_fd = None
    fd = None
    try:
        current_fd = os.dup(root_fd)
        for component in components:
            next_fd = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=current_fd,
            )
            os.close(current_fd)
            current_fd = next_fd
        fd = os.open(
            filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=current_fd,
        )
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            logger.warning('Catalog file %s is not a regular file.', file_id)
            return 'unknown', None
        opened = os.fdopen(fd, 'rb')
        fd = None
        return 'available', opened
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return 'missing', None
        logger.warning('Cannot safely open catalog file %s (errno %s).', file_id, exc.errno)
        return 'unknown', None
    finally:
        if fd is not None:
            os.close(fd)
        if current_fd is not None:
            os.close(current_fd)


def open_catalog_file(archive_file):
    """Return (availability, open file or None), trying every cataloged path."""
    root = getattr(settings, 'IHW_ARCHIVE_ROOT', None)
    if not root:
        return 'unknown', None
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        logger.warning('Cannot open archive root (errno %s).', exc.errno)
        return 'unknown', None

    unknown = False
    paths = archive_file.ihwfilefilepath_set.all()
    try:
        if not paths:
            return 'unknown', None
        filename = archive_file.filename
        if filename in ('', '.', '..') or '/' in filename or '\x00' in filename:
            logger.warning('Invalid catalog filename for file %s.', archive_file.pk)
            return 'unknown', None
        for link in paths:
            status, opened = _open_regular_file(root_fd, link.filepathid.dirpath, filename, archive_file.pk)
            if status == 'available':
                return status, opened
            if status == 'unknown':
                unknown = True
        return ('unknown' if unknown else 'missing'), None
    finally:
        os.close(root_fd)


def open_archive_file(archive_file, directory):
    """Open a file from one cataloged directory without following symlinks."""
    root = getattr(settings, 'IHW_ARCHIVE_ROOT', None)
    if not root:
        return 'unknown', None
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        logger.warning('Cannot open archive root (errno %s).', exc.errno)
        return 'unknown', None
    try:
        return _open_regular_file(root_fd, directory, archive_file.filename, archive_file.pk)
    finally:
        os.close(root_fd)


def open_archive_sidecar(archive_file, relative_path, extensions):
    """Return (availability, open file or None, basename or None)."""
    root = getattr(settings, 'IHW_ARCHIVE_ROOT', None)
    if not root:
        return 'unknown', None, None
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        logger.warning('Cannot open archive root (errno %s).', exc.errno)
        return 'unknown', None, None
    try:
        if not relative_path:
            return 'missing', None, None
        filename = archive_file.filename
        if (
            filename in ('', '.', '..') or '/' in filename or '\x00' in filename
            or not relative_path.endswith('/' + filename)
        ):
            logger.warning('Invalid catalog filename for file %s.', archive_file.pk)
            return 'unknown', None, None
        directory = relative_path[:-(len(filename) + 1)]
        if relative_path.startswith('/'):
            logger.warning('Invalid catalog path for file %s.', archive_file.pk)
            return 'unknown', None, None
        stem = PurePosixPath(filename).with_suffix('').name
        for extension in extensions:
            candidate = stem + extension
            status, opened = _open_regular_file(root_fd, directory, candidate, archive_file.pk)
            if status == 'available':
                return status, opened, candidate
            if status == 'unknown':
                return status, None, None
        return 'missing', None, None
    finally:
        os.close(root_fd)
