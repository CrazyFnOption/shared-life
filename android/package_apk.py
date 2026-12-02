"""Build and verify a signed APK from the same fixed commit as the web release."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = 'app.tongzai.sharedlife'
ASSOCIATION = 'web/public/.well-known/assetlinks.json'
RELATION = 'delegate_permission/common.handle_all_urls'


def run(command, *, cwd=None, capture=False):
    return subprocess.run(command, cwd=cwd, check=True, text=True, capture_output=capture).stdout


def cert_fingerprint(value):
    raw = value.replace(':', '').upper()
    if not re.fullmatch(r'[0-9A-F]{64}', raw):
        raise ValueError('Expected a SHA-256 signing certificate fingerprint')
    return ':'.join(raw[pos:pos + 2] for pos in range(0, 64, 2))


def build(args):
    commit = run(['git', 'rev-parse', '--verify', args.commit + '^{commit}'], cwd=ROOT, capture=True).strip()
    if args.commit != commit:
        raise ValueError('Provide the full fixed candidate commit')
    origin = urlsplit(args.origin)
    if (origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
            or origin.query or origin.fragment or origin.path not in ('', '/')):
        raise ValueError('Provide the same bare HTTPS origin used by the web app')
    android_home = Path(os.environ['ANDROID_HOME'])
    build_tools = android_home / 'build-tools' / '35.0.0'
    apksigner = str(build_tools / 'apksigner')
    aapt2 = str(build_tools / 'aapt2')
    store = args.keystore.resolve()
    password = args.password_file.resolve()
    if not store.is_file() or not password.is_file() or password.stat().st_mode & 0o077 or store.stat().st_mode & 0o077:
        raise ValueError('Signing keystore and password must be protected local files')
    out = args.output.resolve()
    if out.exists():
        raise FileExistsError('Choose a new output location')
    with TemporaryDirectory(prefix='shared-life-apk-') as temporary:
        stage = Path(temporary)
        archive = stage / 'source.tar'
        run(['git', 'archive', '-o', str(archive), commit, 'android', 'web/package.json', ASSOCIATION], cwd=ROOT)
        with tarfile.open(archive) as tar:
            tar.extractall(stage, filter='data')
        web_version = json.loads((stage / 'web/package.json').read_text())['version']
        run([args.gradle, '--no-daemon', '--console=plain', '-p', str(stage / 'android'),
             '-PtongzaiOrigin=' + args.origin.rstrip('/'), ':app:assembleRelease'])
        unsigned = stage / 'android/app/build/outputs/apk/release/app-release-unsigned.apk'
        signed = stage / f'Tongzai-v{web_version}.apk'
        run([apksigner, 'sign', '--ks', str(store), '--ks-key-alias', 'tongzai',
             '--ks-pass', 'file:' + str(password), '--out', str(signed), str(unsigned)])
        certs = run([apksigner, 'verify', '--print-certs', str(signed)], capture=True)
        fingerprints = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([\da-f]+)$',
                                  certs, flags=re.M | re.I)
        if len(fingerprints) != 1:
            raise ValueError('Expected exactly one verified APK signer')
        fingerprint = cert_fingerprint(fingerprints[0])
        association = json.loads((stage / ASSOCIATION).read_text())
        if not any(RELATION in link['relation']
                   and link['target']['namespace'] == 'android_app'
                   and link['target']['package_name'] == PACKAGE
                   and fingerprint in link['target']['sha256_cert_fingerprints'] for link in association):
            raise ValueError('APK signer does not match the fixed website association')
        properties = run([aapt2, 'dump', 'badging', str(signed)], capture=True)
        major, minor, patch = map(int, web_version.split('.'))
        code = major * 1_000_000 + minor * 1_000 + patch
        if not properties.startswith(f"package: name='{PACKAGE}' versionCode='{code}' versionName='{web_version}'"):
            raise ValueError('APK package or version differs from the web release')
        digest = hashlib.sha256(signed.read_bytes()).hexdigest()
        out.mkdir(mode=0o700, parents=True)
        shutil.copyfile(signed, out / signed.name)
        (out / 'SHA256SUMS').write_text(f'{digest}  {signed.name}\n')
        evidence = {'commit': commit, 'version': web_version, 'version_code': code,
                    'package': PACKAGE, 'signer_sha256': fingerprint, 'apk_sha256': digest}
        (out / 'apk-build.json').write_text(json.dumps(evidence, indent=2) + '\n')
        print(f'{out / signed.name}\nSHA-256 {digest}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--keystore', required=True, type=Path)
    parser.add_argument('--password-file', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--gradle', default='gradle')
    build(parser.parse_args())


if __name__ == '__main__':
    main()
