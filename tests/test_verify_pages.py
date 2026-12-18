import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from verify_pages import REQUIRED, verify_archive


class PagesArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.public = Path(tmp.name) / 'public'
        self.archive = Path(tmp.name) / 'artifact.tar'
        self.files = sorted(REQUIRED | {'assets/site.js'})
        for name in self.files:
            path = self.public / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())

    def pack(self, names, extra=None):
        with tarfile.open(self.archive, 'w') as bundle:
            for name in names:
                bundle.add(self.public / name, arcname='./' + name)
            if extra:
                bundle.addfile(extra, io.BytesIO())

    def test_all_assets_must_match_even_when_sizes_match(self):
        self.pack(self.files)
        self.assertEqual(verify_archive(self.archive, self.public), len(self.files))
        (self.public / 'assets/site.js').write_bytes(b'x' * len('assets/site.js'))
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            verify_archive(self.archive, self.public)

    def test_omission_and_duplicate(self):
        for names in (self.files[1:], self.files + self.files[:1]):
            with self.subTest(count=len(names)), self.assertRaises(ValueError):
                self.pack(names)
                verify_archive(self.archive, self.public)

    def test_invalid_members(self):
        for name in ['extra', '../escape', '/absolute', 'data/../../escape', 'bad\\path', 'link']:
            member = tarfile.TarInfo(name)
            if name == 'link':
                member.type = tarfile.SYMTYPE
                member.linkname = 'index.html'
            self.pack(self.files, member)
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify_archive(self.archive, self.public)

    def test_incomplete_generation_cannot_agree_with_incomplete_tar(self):
        (self.public / 'data/permits.json').write_bytes(b'')
        self.pack(self.files)
        with self.assertRaisesRegex(ValueError, 'required'):
            verify_archive(self.archive, self.public)

    def test_truncated_tar(self):
        self.pack(self.files)
        self.archive.write_bytes(self.archive.read_bytes()[:800])
        with self.assertRaises((tarfile.TarError, ValueError)):
            verify_archive(self.archive, self.public)
