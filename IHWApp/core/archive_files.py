import errno
import logging
import os
import stat

from django.conf import settings


logger = logging.getLogger(__name__)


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
            directory = link.filepathid.dirpath
            components = directory.split('/') if directory else []
            if any(part in ('', '.', '..') or '\x00' in part for part in components):
                logger.warning('Invalid catalog path for file %s.', archive_file.pk)
                unknown = True
                continue
            current_fd = os.dup(root_fd)
            fd = None
            try:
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
                    logger.warning('Catalog file %s is not a regular file.', archive_file.pk)
                    unknown = True
                    continue
                opened = os.fdopen(fd, 'rb')
                fd = None
                return 'available', opened
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    logger.warning('Cannot safely open catalog file %s (errno %s).', archive_file.pk, exc.errno)
                    unknown = True
            finally:
                if fd is not None:
                    os.close(fd)
                os.close(current_fd)
        return ('unknown' if unknown else 'missing'), None
    finally:
        os.close(root_fd)
