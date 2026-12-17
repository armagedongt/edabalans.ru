"""Locked backup/restore of derived diary shares; never reads source diaries.

Run inside backend as its normal app user. Backup writes a tar to stdout;
restore takes an archive and an explicit, empty destination directory.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import tempfile
from uuid import UUID


DEFAULT_ROOT = Path('/var/lib/edabalans/client-diary-shares')
LOCK_NAME = '.share-store.lock'
SHARED = re.compile(r'shared-([0-9a-f]{64})\.(html|owner)\Z')
POINTER = re.compile(r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.share\Z')
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}\Z')
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_FILES = 10000


def _safe_regular(path: Path) -> None:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f'Not a regular file: {path.name}')


@contextmanager
def share_store_lock(root: Path):
    """Cooperate with publishers for one consistent committed snapshot."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Share root must be an existing real directory')
    lock = root / LOCK_NAME
    if lock.exists() or lock.is_symlink():
        _safe_regular(lock)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(lock, flags, 0o600)
    try:
        os.chmod(lock, 0o600)
        if os.name == 'nt':
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b'\0')
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _pointer_stem(name: str, content: bytes) -> str:
    try:
        token = content.decode('ascii').strip()
    except UnicodeError as exc:
        raise ValueError(f'Invalid token: {name}') from exc
    if not TOKEN.fullmatch(token):
        raise ValueError(f'Invalid token: {name}')
    return 'shared-' + hashlib.sha256(token.encode('ascii')).hexdigest()


def _validate(files: dict[str, bytes]) -> None:
    for name, content in files.items():
        shared = SHARED.fullmatch(name)
        pointer = POINTER.fullmatch(name)
        if not shared and not pointer:
            raise ValueError(f'Invalid durable filename: {name}')
        if shared and shared[2] == 'owner':
            try:
                owner = content.decode('ascii').strip()
                if str(UUID(owner)) != owner:
                    raise ValueError('Noncanonical UUID')
            except (UnicodeError, ValueError) as exc:
                raise ValueError(f'Invalid owner: {name}') from exc
        elif shared:
            if name[:-5] + '.owner' not in files:
                raise ValueError(f'HTML without owner: {name}')
        elif pointer:
            stem = _pointer_stem(name, content)
            if stem + '.html' not in files or stem + '.owner' not in files:
                raise ValueError(f'Pointer without committed share: {name}')
            if files[stem + '.owner'].decode('ascii').strip() != pointer[1]:
                raise ValueError(f'Pointer owner mismatch: {name}')


def backup(root: Path, output) -> None:
    with share_store_lock(root):
        files = {}
        for path in sorted(Path(root).iterdir()):
            # Even temporary files must not conceal a link or directory.
            _safe_regular(path)
            if path.name == LOCK_NAME or path.name.endswith('.tmp'):
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError('Share file exceeds archive limit')
            files[path.name] = path.read_bytes()
            if len(files) > MAX_FILES or sum(map(len, files.values())) > MAX_TOTAL_BYTES:
                raise ValueError('Share store exceeds archive limit')
        # Publisher commits HTML -> pointer -> owner. Without the final owner
        # marker, these known files can only be an interrupted first publish.
        # Keep every owner (including revoked authority); malformed state still
        # fails validation rather than being silently discarded.
        committed = {}
        for name, content in files.items():
            shared = SHARED.fullmatch(name)
            if shared and shared[2] == 'html' and name[:-5] + '.owner' not in files:
                continue
            if POINTER.fullmatch(name) and _pointer_stem(name, content) + '.owner' not in files:
                continue
            committed[name] = content
        files = committed
        _validate(files)
        with tarfile.open(fileobj=output, mode='w|', format=tarfile.PAX_FORMAT) as archive:
            for name, content in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(content)
                member.mode = 0o600
                archive.addfile(member, io.BytesIO(content))


def restore(archive_input, destination: Path) -> None:
    # Fully read and validate before touching the destination or writing files.
    files = {}
    total_bytes = 0
    with tarfile.open(fileobj=archive_input, mode='r|*') as archive:
        for member in archive:
            if not member.isfile() or not (SHARED.fullmatch(member.name) or POINTER.fullmatch(member.name)):
                raise ValueError(f'Unsafe archive member: {member.name}')
            if member.name in files:
                raise ValueError(f'Duplicate archive member: {member.name}')
            total_bytes += member.size
            if member.size < 0 or member.size > MAX_FILE_BYTES or total_bytes > MAX_TOTAL_BYTES or len(files) >= MAX_FILES:
                raise ValueError('Archive exceeds restore limit')
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError('Missing archive content')
            files[member.name] = stream.read()
            if len(files[member.name]) != member.size:
                raise ValueError('Truncated archive member')
    _validate(files)
    destination = Path(destination)
    if destination.is_symlink():
        raise ValueError('Destination must be a real directory')
    destination.mkdir(mode=0o700, parents=False, exist_ok=True)
    with share_store_lock(destination):
        if any(path.name != LOCK_NAME for path in destination.iterdir()):
            raise ValueError('Restore destination must be empty')
        os.chmod(destination, 0o700)
        staged = []
        try:
            for name, content in files.items():
                fd, temp = tempfile.mkstemp(suffix='.tmp', dir=destination)
                staged.append((Path(temp), destination / name))
                with os.fdopen(fd, 'wb') as output:
                    output.write(content)
                    output.flush()
                    os.fsync(output.fileno())
                os.chmod(temp, 0o600)
            for temp, target in staged:
                os.replace(temp, target)
        finally:
            for temp, _ in staged:
                temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    backup_parser = commands.add_parser('backup')
    backup_parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    restore_parser = commands.add_parser('restore')
    restore_parser.add_argument('archive', type=Path)
    restore_parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'backup':
        backup(args.root, sys.stdout.buffer)
    else:
        with args.archive.open('rb') as source:
            restore(source, args.destination)


if __name__ == '__main__':
    main()
