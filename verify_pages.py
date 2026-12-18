"""Verify the downloaded Pages TAR in memory before deploying it."""
import hashlib
import sys
import tarfile
from pathlib import Path, PurePosixPath

REQUIRED = {
    'index.html', 'data/permits.json', 'data/permits.csv', 'data/sources.json',
    'data/reno-planning.json', 'data/reno-planning.csv', 'reno-planning.html',
    'data/carson-city-planning.json', 'data/carson-city-planning.csv', 'data/source-health.csv',
    'assets/dashboard-layout-v1.css', 'assets/issued-dashboard-v1.js',
    'assets/permit-appearance-v1.js', 'assets/permit-geography-v1.css',
    'assets/permit-geography-v1.js', 'assets/permit-ui-v1.css', 'assets/permit-ui-v1.js',
    'data/carson-city-planning.csv.html', 'data/permits.csv.html',
    'data/reno-planning.csv.html', 'data/source-health.csv.html',
    'feeds/commercial.xml', 'feeds/multifamily.xml', 'feeds/new-construction.xml',
    'feeds/single-family.xml', 'feeds/top-opportunities.xml',
}


def verify_archive(archive, public):
    expected = {}
    for path in public.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected link in generated site')
        if path.is_file():
            expected[path.relative_to(public).as_posix()] = path
    if not REQUIRED <= expected.keys() or any(not expected[k].stat().st_size for k in REQUIRED):
        raise ValueError('Missing or empty required Pages asset')

    seen = set()
    with tarfile.open(archive, 'r:') as bundle:
        for member in bundle:
            path = PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or '\\' in member.name:
                raise ValueError('Unsafe Pages member')
            if member.isdir():
                continue
            key = path.as_posix()
            if member.name not in {key, './' + key}:
                raise ValueError('Ambiguous Pages member path')
            if not member.isfile() or key not in expected or key in seen:
                raise ValueError('Unexpected, repeated or nonregular Pages member')
            source = expected[key]
            if member.size != source.stat().st_size or bundle.extractfile(member).read() != source.read_bytes():
                raise ValueError(f'Pages content mismatch: {key}')
            seen.add(key)
    if seen != expected.keys():
        raise ValueError('Incomplete Pages archive')
    return len(seen)


if __name__ == '__main__':
    archive, public = map(Path, sys.argv[1:])
    count = verify_archive(archive, public)
    print('Verified Pages TAR:', hashlib.sha256(archive.read_bytes()).hexdigest(), count, 'files')
