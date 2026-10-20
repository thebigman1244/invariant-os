#!/usr/bin/env python3
"""Authenticate live-build's installer downloads before its build can use them.

Only the reviewed Debian 13 amd64/live installer layout is supported. A private,
read-only tmpfs supplies the vendor's cache, so a cache miss fails closed and
mutable installer output cannot hardlink back to an authenticated input.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import datetime
import email.utils
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.parse
import urllib.request

PRIMARY_KEYS = frozenset(('04B54C3CDCA79751B16BC6B5225629DF75B188BD',
                          '41587F7DB8C774BCCF131416762F67A0B2C39DE4'))
VENDOR_SHA256 = '20a23b6625e3cbd7f38f28fc36d78dd664ec3ca1d82041e221d2ce90c78afd0b'
ARCHIVE = 'https://deb.debian.org/debian'
MANIFEST = 'main/installer-amd64/current/images/SHA256SUMS'
BOOT_FILES = ('cdrom/vmlinuz', 'cdrom/initrd.gz', 'cdrom/gtk/vmlinuz', 'cdrom/gtk/initrd.gz')
AREAS = ('main', 'contrib', 'non-free', 'non-free-firmware')
MINIMUM_RELEASE_DATE = datetime.datetime(2026, 9, 12, tzinfo=datetime.timezone.utc)
METADATA_LIMIT = 2 * 1024 * 1024


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def configuration(root: Path) -> dict:
    required = {'LB_MODE', 'LB_IMAGE_TYPE', 'LB_ARCHITECTURE', 'LB_DEBIAN_INSTALLER',
        'LB_DEBIAN_INSTALLER_DISTRIBUTION', 'LB_DEBIAN_INSTALLER_GUI',
        'LB_PARENT_DEBIAN_INSTALLER_DISTRIBUTION', 'LB_PARENT_ARCHIVE_AREAS',
        'LB_PARENT_MIRROR_CHROOT', 'LB_PARENT_MIRROR_DEBIAN_INSTALLER'}
    result = {}
    for name in ('common', 'bootstrap', 'binary'):
        path = root/'config'/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 128*1024:
            raise ValueError('Expected ordinary generated live-build configuration files.')
        for original in path.read_text(encoding='utf-8').splitlines():
            line = original.strip()
            if not line or line.startswith('#'):
                continue
            match = re.fullmatch(r'([A-Z0-9_]+)="([^"\\$`\r\n]*)"', line)
            if match is None:
                raise ValueError('Expected literal generated configuration, without executable shell syntax.')
            key = match[1]
            if key not in required:
                continue
            if key in result:
                raise ValueError('Installer configuration must contain unique literal values: '+key)
            result[key] = match[2]
    fixed = {'LB_MODE':'debian', 'LB_IMAGE_TYPE':'iso-hybrid', 'LB_ARCHITECTURE':'amd64',
        'LB_DEBIAN_INSTALLER':'live', 'LB_DEBIAN_INSTALLER_DISTRIBUTION':'trixie',
        'LB_DEBIAN_INSTALLER_GUI':'true', 'LB_PARENT_DEBIAN_INSTALLER_DISTRIBUTION':''}
    if set(result) != required or any(result[key] != value for key, value in fixed.items()):
        raise ValueError('Only the reviewed Debian trixie amd64 live-installer configuration is supported.')
    if result['LB_PARENT_ARCHIVE_AREAS'].split() != list(AREAS):
        raise ValueError('The installer archive areas differ from the reviewed layout.')
    mirrors = {'http://deb.debian.org/debian/', ARCHIVE+'/'}
    if any(result[key] not in mirrors for key in ('LB_PARENT_MIRROR_CHROOT', 'LB_PARENT_MIRROR_DEBIAN_INSTALLER')):
        raise ValueError('The installer mirror differs from the reviewed Debian archive.')
    return result


def valid_signatures(status: str, returncode: int) -> set[str]:
    valid = set()
    for line in status.splitlines():
        fields = line.split()
        if fields[:2] == ['[GNUPG:]', 'VALIDSIG']:
            if len(fields) != 12 or fields[9] not in ('8', '9', '10'):
                raise ValueError('The signed Release uses an unexpected status format or weak digest.')
            valid.add(fields[11])  # Primary key, including signatures made by signing subkeys.
        if len(fields) >= 2 and fields[1] in ('BADSIG', 'REVKEYSIG', 'EXPKEYSIG', 'EXPSIG'):
            raise ValueError('The signed Release has an invalid, revoked or expired signature.')
    if returncode or not PRIMARY_KEYS <= valid:
        raise ValueError('Both pinned Debian trixie archive and stable-release signatures are required.')
    return valid


def release_records(data: bytes, now: datetime.datetime) -> tuple[dict, dict]:
    fields, records = {}, {}
    section = None
    for line in data.decode('utf-8').splitlines():
        if line[:1].isspace():
            if section == 'SHA256':
                match = re.fullmatch(r'\s+([0-9a-f]{64})\s+([0-9]+)\s+(\S+)', line)
                if not match or match[3] in records or len(match[2]) > 12:
                    raise ValueError('Ambiguous or malformed signed Release SHA-256 record.')
                records[match[3]] = (match[1], int(match[2]))
            continue
        if not line:
            continue
        match = re.fullmatch(r'([A-Za-z0-9-]+):(?: (.*))?', line)
        if not match or match[1] in fields:
            raise ValueError('Ambiguous or malformed signed Release field.')
        section = match[1]
        fields[section] = match[2] or ''
    if (fields.get('Origin') != 'Debian' or fields.get('Codename') != 'trixie'
            or fields.get('Suite') != 'stable' or 'amd64' not in fields.get('Architectures', '').split()
            or not set(AREAS) <= set(fields.get('Components', '').split())):
        raise ValueError('The signed Release is not the expected Debian trixie stable archive.')
    date = email.utils.parsedate_to_datetime(fields['Date'])
    if date.tzinfo is None or date < MINIMUM_RELEASE_DATE or date > now+datetime.timedelta(minutes=10):
        raise ValueError('The signed Release is older than the reviewed floor or from the future.')
    if 'Valid-Until' in fields:
        expiry = email.utils.parsedate_to_datetime(fields['Valid-Until'])
        if expiry.tzinfo is None or now > expiry:
            raise ValueError('The signed Release has expired.')
    return fields, records


def installer_hashes(data: bytes) -> dict[str, str]:
    result = {}
    for line in data.decode('utf-8').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64}) [ *](\S+)', line)
        if not match:
            raise ValueError('Unexpected authenticated installer checksum syntax.')
        name = match[2].removeprefix('./')
        if (name in result or name.startswith('/') or any(part in ('', '.', '..') for part in name.split('/'))
                or '\\' in name):
            raise ValueError('Ambiguous or unsafe authenticated installer checksum path.')
        result[name] = match[1]
    if not set(BOOT_FILES) <= result.keys():
        raise ValueError('The authenticated checksum manifest omits a required installer file.')
    return result


class _HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != 'https':
            raise ValueError('An installer download redirected outside HTTPS.')
        return super().redirect_request(request, file, code, message, headers, newurl)


def download(url: str, target: Path, maximum: int, expected=None) -> dict:
    if urllib.parse.urlsplit(url).scheme != 'https':
        raise ValueError('Installer authentication downloads require HTTPS.')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HTTPSRedirect())
    sha, size = hashlib.sha256(), 0
    with opener.open(url, timeout=45) as response, target.open('xb') as output:
        while block := response.read(min(65536, maximum+1-size)):
            size += len(block)
            if size > maximum:
                raise ValueError('An installer download exceeded its size bound.')
            sha.update(block)
            output.write(block)
    actual = sha.hexdigest(), size
    if expected is not None and actual != expected:
        raise ValueError('An installer download differs from its authenticated SHA-256/size.')
    target.chmod(0o444)
    return {'url':url, 'sha256':actual[0], 'bytes':size}


def authenticated_inputs(root: Path, work: Path, *, keyring=Path('/usr/share/keyrings/debian-archive-keyring.gpg'),
                         vendor=Path('/usr/lib/live/build/installer_debian-installer')) -> tuple[list, dict]:
    config = configuration(root)
    if vendor.is_symlink() or digest(vendor.read_bytes()) != VENDOR_SHA256:
        raise ValueError('The live-build installer script changed; review its cache contract before building.')
    info = keyring.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError('The Debian archive keyring must be an ordinary root-owned protected file.')
    signed = work/'InRelease'
    release_download = download(ARCHIVE+'/dists/trixie/InRelease', signed, METADATA_LIMIT)
    plain = work/'Release'
    result = subprocess.run(['/usr/bin/gpgv', '--homedir', str(work), '--keyring', str(keyring),
        '--status-fd', '1', '--output', str(plain), str(signed)], capture_output=True, text=True, timeout=30)
    signatures = valid_signatures(result.stdout, result.returncode)
    fields, release = release_records(plain.read_bytes(), datetime.datetime.now(datetime.timezone.utc))
    manifest_path = work/'SHA256SUMS'
    if MANIFEST not in release or not 0 < release[MANIFEST][1] <= METADATA_LIMIT:
        raise ValueError('The signed Release omits or oversizes the installer checksum manifest.')
    manifest_download = download(ARCHIVE+'/dists/trixie/'+MANIFEST, manifest_path,
                                 METADATA_LIMIT, release[MANIFEST])
    hashes = installer_hashes(manifest_path.read_bytes())
    entries, downloads = [], []
    for number, name in enumerate(BOOT_FILES):
        path = work/('boot-'+str(number))
        record = download(ARCHIVE+'/dists/trixie/main/installer-amd64/current/images/'+name,
                          path, 128*1024*1024)
        if record['sha256'] != hashes[name]:
            raise ValueError('An installer boot file differs from its authenticated checksum: '+name)
        cache_url = config['LB_PARENT_MIRROR_DEBIAN_INSTALLER']+'/dists/trixie/main/installer-amd64/current/images/'+name
        entries.append((cache_url.replace('/', '_'), path))
        downloads.append(dict(record, path=name, cache_key=entries[-1][0]))
    components = {}
    for area in AREAS:
        name = area+'/binary-amd64/Release'
        if name not in release or not 0 < release[name][1] <= METADATA_LIMIT:
            raise ValueError('The signed Release omits or oversizes component metadata: '+name)
        path = work/(area+'-Release')
        record = download(ARCHIVE+'/dists/trixie/'+name, path, METADATA_LIMIT, release[name])
        cache_url = config['LB_PARENT_MIRROR_CHROOT']+'/dists/trixie/'+name
        entries.append((cache_url.replace('/', '_'), path))
        downloads.append(dict(record, path=name, cache_key=entries[-1][0]))
        components[name] = path.read_text(encoding='utf-8')
    report = {'scope':'four installer boot downloads and four component Release files before live-build use',
        'reviewed_vendor_sha256':VENDOR_SHA256, 'configuration':config,
        'trusted_primary_fingerprints':sorted(PRIMARY_KEYS), 'valid_primary_fingerprints':sorted(signatures),
        'keyring_sha256':digest(keyring.read_bytes()), 'keyring_base64':base64.b64encode(keyring.read_bytes()).decode('ascii'),
        'gpg_status':result.stdout, 'release_download':release_download, 'signed_release':signed.read_text(encoding='utf-8'),
        'release_date':fields['Date'], 'release_date_floor':MINIMUM_RELEASE_DATE.isoformat(),
        'valid_until':fields.get('Valid-Until'), 'full_antirollback_or_freshness_claim':False,
        'manifest_download':manifest_download, 'installer_manifest':manifest_path.read_text(encoding='utf-8'),
        'component_release_text':components, 'authenticated_downloads':downloads,
        'whole_iso_inventory_or_release_signature':False}
    return entries, report


@contextmanager
def readonly_cache(root: Path, entries: list):
    if os.readlink('/proc/self/ns/mnt') == os.readlink('/proc/1/ns/mnt'):
        raise ValueError('The installer cache needs its own private mount namespace.')
    subprocess.run(['/usr/bin/mount', '--make-rprivate', '/'], check=True)
    cache = root/'cache'/'installer_debian-installer'
    if root.is_symlink() or (root/'cache').is_symlink() or cache.is_symlink():
        raise ValueError('The installer cache must not follow a symlink.')
    cache.mkdir(parents=True, exist_ok=True)
    if any(cache.iterdir()):
        raise ValueError('Refusing an existing installer cache; use a fresh build directory.')
    mounted = False
    try:
        subprocess.run(['/usr/bin/mount', '-t', 'tmpfs', '-o', 'size=256m,mode=0755,nodev,nosuid,noexec',
            'invariant-verified-installer', str(cache)], check=True)
        mounted = True
        if cache.stat().st_dev == root.stat().st_dev:
            raise ValueError('Installer cache must use a different filesystem to prevent vendor hardlinks.')
        names = set()
        for name, source in entries:
            if name in names or not re.fullmatch(r'https?:__[A-Za-z0-9_.:-]+', name):
                raise ValueError('Unexpected or duplicate installer cache key.')
            names.add(name)
            shutil.copyfile(source, cache/name)
            (cache/name).chmod(0o444)
        subprocess.run(['/usr/bin/mount', '-o', 'remount,ro', str(cache)], check=True)
        # Root must also be unable to create an unverified fallback download.
        try:
            descriptor = os.open(cache/'.invariant-write-probe', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as error:
            if error.errno != 30:  # EROFS, not a permissions-only failure.
                raise
        else:
            os.close(descriptor)
            raise ValueError('The installer cache is writable.')
        yield {'different_filesystem':True, 'read_only_verified':True, 'entries':len(names)}
    finally:
        if mounted:
            subprocess.run(['/usr/bin/umount', str(cache)], check=True)
        cache.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if (os.geteuid() != 0 or os.environ.get('INVARIANT_BUILD_CONTAINER') != '1'
            or not Path('/.dockerenv').exists() or Path.cwd() != Path('/build/live')):
        raise ValueError('Use the disposable Debian image builder in its private mount namespace.')
    output = args.output.resolve()
    if output.exists() or output.parent != Path('/out'):
        raise ValueError('Use a new installer input report in the build output directory.')
    report = {'passed':False, 'pre_use_verification':False, 'cache_cleanup_confirmed':False}
    def save():
        output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    try:
        with tempfile.TemporaryDirectory(prefix='invariant-installer-auth-', dir='/build') as temporary:
            work = Path(temporary)
            work.chmod(0o700)
            entries, authenticated = authenticated_inputs(Path.cwd(), work)
            report.update(authenticated)
            with readonly_cache(Path.cwd(), entries) as cache:
                report.update(pre_use_verification=True, cache=cache)
                save()
                environment = dict(os.environ)
                environment.pop('CP_OPTIONS', None)
                result = subprocess.run(['/usr/bin/lb', 'build'], env=environment, check=False)
                report['build_returncode'] = result.returncode
            report['cache_cleanup_confirmed'] = True
            report['passed'] = result.returncode == 0
    except Exception as error:
        report['error'] = type(error).__name__+': '+str(error)
    save()
    print('Installer input verification: '+('passed' if report['passed'] else 'FAILED'), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
