import hashlib
import io
import multiprocessing
import os
from pathlib import Path
import stat
import tarfile
import tempfile
import unittest

from app.client_diary_share_store import backup, restore, share_store_lock


OWNER = '11111111-1111-4111-8111-111111111111'
TOKEN = 'A' * 43
STEM = 'shared-' + hashlib.sha256(TOKEN.encode()).hexdigest()


def make_archive(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as archive:
        for name, value in entries:
            member = tarfile.TarInfo(name)
            if isinstance(value, bytes):
                member.size = len(value)
                archive.addfile(member, io.BytesIO(value))
            else:
                member.type = value
                member.linkname = 'outside'
                archive.addfile(member)
    output.seek(0)
    return output


def locked_writer(root, ready, release):
    with share_store_lock(Path(root)):
        ready.set()
        if not release.wait(8):
            raise RuntimeError('Test writer release timed out')
        (Path(root) / (STEM + '.html')).write_bytes(b'<html>committed after release</html>')


def concurrent_backup(root, output_path, attempt, completed):
    attempt.set()
    with Path(output_path).open('wb') as output:
        backup(Path(root), output)
    completed.set()


class ShareStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'source'
        self.root.mkdir()
        self.target = Path(self.temp.name) / 'restored'

    def populate(self, active=True):
        (self.root / (STEM + '.html')).write_bytes(b'<html>synthetic</html>')
        (self.root / (STEM + '.owner')).write_text(OWNER, encoding='ascii')
        if active:
            (self.root / (OWNER + '.share')).write_text(TOKEN, encoding='ascii')

    def snapshot(self):
        output = io.BytesIO()
        backup(self.root, output)
        output.seek(0)
        return output

    def test_backup_waits_for_cooperating_writer_and_captures_commit(self):
        self.populate()
        context = multiprocessing.get_context('spawn')
        ready, release, attempt, completed = [context.Event() for _ in range(4)]
        archive_path = Path(self.temp.name) / 'concurrent.tar'
        writer = context.Process(target=locked_writer, args=(str(self.root), ready, release))
        reader = context.Process(target=concurrent_backup,
                                 args=(str(self.root), str(archive_path), attempt, completed))
        started = []
        try:
            writer.start()
            started.append(writer)
            self.assertTrue(ready.wait(5), 'Writer did not acquire the store lock')
            reader.start()
            started.append(reader)
            self.assertTrue(attempt.wait(5), 'Backup did not attempt to read')
            self.assertFalse(completed.wait(0.5), 'Backup bypassed the held publisher lock')
            self.assertTrue(writer.is_alive(), 'Writer exited before release')
            release.set()
            self.assertTrue(completed.wait(5), 'Backup did not finish after release')
            for process in started:
                process.join(5)
                self.assertEqual(process.exitcode, 0)
            with archive_path.open('rb') as archive:
                restore(archive, self.target)
            self.assertEqual((self.target / (STEM + '.html')).read_bytes(),
                             b'<html>committed after release</html>')
            self.assertEqual((self.target / (OWNER + '.share')).read_text(), TOKEN)
        finally:
            release.set()
            for process in started:
                if process.is_alive():
                    process.terminate()
                process.join(5)

    def test_roundtrip_active_revoked_and_empty(self):
        for state in ('active', 'revoked', 'owner-only', 'empty'):
            with self.subTest(state=state):
                for path in self.root.iterdir():
                    path.unlink()
                if state != 'empty':
                    self.populate(active=state == 'active')
                if state == 'owner-only':
                    (self.root / (STEM + '.html')).unlink()
                target = self.target / state
                self.target.mkdir(exist_ok=True)
                restore(self.snapshot(), target)
                actual = {p.name: p.read_bytes() for p in target.iterdir() if p.name != '.share-store.lock'}
                expected = {p.name: p.read_bytes() for p in self.root.iterdir() if p.name != '.share-store.lock'}
                self.assertEqual(actual, expected)
                if state in ('revoked', 'owner-only'):
                    self.assertIn(STEM + '.owner', actual)
                    self.assertNotIn(OWNER + '.share', actual)

    def test_temporary_files_excluded_and_public_marker_rejected(self):
        self.populate()
        (self.root / (STEM + '.html.pending.tmp')).write_bytes(b'uncommitted')
        with tarfile.open(fileobj=self.snapshot()) as archive:
            self.assertEqual(set(archive.getnames()), {STEM + '.html', STEM + '.owner', OWNER + '.share'})
        (self.root / (STEM + '.public')).write_bytes(b'')
        with self.assertRaises(ValueError):
            self.snapshot()

    def test_backup_ignores_only_uncommitted_publish_prefixes(self):
        html = self.root / (STEM + '.html')
        pointer = self.root / (OWNER + '.share')
        html.write_bytes(b'<html>uncommitted</html>')
        for phase in ('html', 'html-and-pointer'):
            with self.subTest(phase=phase):
                if phase == 'html-and-pointer':
                    pointer.write_text(TOKEN, encoding='ascii')
                with tarfile.open(fileobj=self.snapshot()) as archive:
                    self.assertEqual(archive.getnames(), [])
        (self.root / (STEM + '.owner')).write_text(OWNER, encoding='ascii')
        with tarfile.open(fileobj=self.snapshot()) as archive:
            self.assertEqual(set(archive.getnames()),
                             {STEM + '.html', STEM + '.owner', OWNER + '.share'})
        (self.root / (STEM + '.owner')).unlink()
        for malformed in (b'invalid-token', b'\xff'):
            pointer.write_bytes(malformed)
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                self.snapshot()

    def test_reject_unsafe_members_before_creating_destination(self):
        for name, value in [('../escape', b'x'), ('/absolute', b'x'),
                            ('nested/' + STEM + '.html', b'x'),
                            (STEM + '.html', tarfile.SYMTYPE),
                            (STEM + '.html', tarfile.LNKTYPE),
                            (STEM + '.html', tarfile.DIRTYPE)]:
            with self.subTest(name=name, value=value):
                with self.assertRaises(ValueError):
                    restore(make_archive([(name, value)]), self.target)
                self.assertFalse(self.target.exists())

    def test_corrupt_and_inconsistent_archives_rejected(self):
        cases = [io.BytesIO(b'not a tar'),
                 make_archive([(STEM + '.html', b'orphan')]),
                 make_archive([(STEM + '.owner', b'bad uuid')]),
                 make_archive([(OWNER + '.share', TOKEN.encode())]),
                 make_archive([(STEM + '.owner', OWNER.encode()), (STEM + '.owner', OWNER.encode())]),
                 make_archive([(STEM + '.owner', OWNER.encode()), (STEM + '.html', b'content'),
                               (OWNER + '.share', ('B' * 43).encode())])]
        for archive in cases:
            with self.subTest(archive=archive):
                with self.assertRaises((ValueError, tarfile.TarError)):
                    restore(archive, self.target)
                self.assertFalse(self.target.exists())
        self.populate()
        truncated = self.snapshot().getvalue()[:600]
        with self.assertRaises((ValueError, tarfile.TarError)):
            restore(io.BytesIO(truncated), self.target)

    def test_restore_refuses_nonempty_destination_without_overwriting(self):
        self.populate()
        self.target.mkdir()
        keep = self.target / 'keep'
        keep.write_bytes(b'unchanged')
        with self.assertRaises(ValueError):
            restore(self.snapshot(), self.target)
        self.assertEqual(keep.read_bytes(), b'unchanged')
        self.assertFalse((self.target / (STEM + '.html')).exists())

    @unittest.skipIf(os.name == 'nt', 'POSIX modes and symlinks')
    def test_permissions_and_symlink_rejection(self):
        self.populate()
        restore(self.snapshot(), self.target)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o700)
        for path in self.target.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        (self.root / 'bad.tmp').symlink_to(self.target / (STEM + '.html'))
        with self.assertRaises(ValueError):
            self.snapshot()
        with self.assertRaises(ValueError):
            restore(make_archive([]), self.root / 'bad.tmp')

    def test_existing_lock_allowed_in_empty_restore(self):
        self.target.mkdir()
        with share_store_lock(self.target):
            pass
        restore(make_archive([]), self.target)
        self.assertEqual([p.name for p in self.target.iterdir()], ['.share-store.lock'])


if __name__ == '__main__':
    unittest.main()
