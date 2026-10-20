#!/usr/bin/env python3
"""Verify the exact managed files packaged in the live SquashFS, without booting.

Run only in the disposable root builder. The product preflight remains unchanged;
its fixed paths are rebased only in this separate build-time reader.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
PATHS=('var/lib/invariant/managed','var/lib/dpkg/status','usr/lib/invariant',
       'usr/share/invariant/managed-image.json')


def image_reader(root):
    sys.path.insert(0,str(ROOT/'app'))
    spec=importlib.util.spec_from_file_location('_invariant_image_reader',ROOT/'app/managed_runtime.py')
    reader=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=reader
    spec.loader.exec_module(reader)
    for name,relative in (('STORE','var/lib/invariant/managed'),
            ('REGISTRY','var/lib/invariant/managed/current.json'),('STATUS','var/lib/dpkg/status'),
            ('LIBRARY','usr/lib/invariant'),('IMAGE_MANIFEST','usr/share/invariant/managed-image.json')):
        setattr(reader,name,root/relative)
    return reader


def inspect_tree(root):
    reader=image_reader(root)
    runtime=reader.open_image_runtime()
    stamp=reader._read_root(reader.IMAGE_MANIFEST,32768)
    provenance=reader._read_root(runtime.expected.runtime_files/'share/invariant/runtime-provenance.json',16*1024*1024)
    json.loads(provenance)
    packages=subprocess.run(['/usr/bin/dpkg-query','--admindir='+str(reader.STATUS.parent),
        '-W','-f=${binary:Package}\t${Version}\n'],check=True,capture_output=True,timeout=30).stdout
    if not packages or len(packages)>16*1024*1024:
        raise ValueError('The image package inventory is missing or too large.')
    return {'passed':True,'generation':runtime.generation.name,
        'app_commit':runtime.expected.app_commit,'runtime_commit':runtime.expected.runtime_commit,
        'registry_sha256':runtime.registration_sha256,
        'packaged_status_sha256':hashlib.sha256(reader._read_root(reader.STATUS,32*1024*1024)).hexdigest()},stamp,provenance,packages


def extract(image,root):
    if root.exists():
        raise FileExistsError('Image inspection requires a new extraction directory.')
    subprocess.run(['/usr/bin/unsquashfs','-no-progress','-no-wildcards','-d',str(root),str(image),*PATHS],
        check=True,timeout=600)


def status_diagnostic(root):
    # Diagnostic data never replaces the registration or authorizes a launch.
    try:
        reader=image_reader(root)
        registry=json.loads(reader._read_root(reader.REGISTRY,2*1024*1024))
        expected=registry['host_status_sha256']
        raw=reader._read_root(reader.STATUS,32*1024*1024)
        result={'expected_status_sha256':expected,'actual_status_sha256':hashlib.sha256(raw).hexdigest()}
        generation=registry['generation']
        if not isinstance(generation,str) or len(generation)!=32 or any(c not in '0123456789abcdef' for c in generation):
            return result
        original=reader._read_root(reader.STORE/'generations'/generation/'host-status',32*1024*1024)
        if hashlib.sha256(original).hexdigest()!=expected:
            result['snapshot_matches_registration']=False
            return result
        def paragraphs(data):
            records={}
            for paragraph in data.decode('utf-8').split('\n\n'):
                fields=dict(line.split(': ',1) for line in paragraph.splitlines() if ': ' in line and not line.startswith((' ','\t')))
                if 'Package' in fields:
                    records[(fields['Package'],fields.get('Architecture',''))]=fields
            return records
        before,after=paragraphs(original),paragraphs(raw)
        changes=[]
        for key in sorted(before.keys()|after.keys()):
            old,new=before.get(key,{}),after.get(key,{})
            if old!=new:
                changes.append({'package':key[0],'architecture':key[1],
                    'before_version':old.get('Version'),'after_version':new.get('Version'),
                    'changed_fields':sorted(field for field in old.keys()|new.keys() if old.get(field)!=new.get(field))})
        result['changed_packages']=changes
        result['bytes_changed_without_field_change']=not changes and original!=raw
        return result
    except (OSError,ValueError,KeyError) as error:
        return {'diagnostic_error':str(error)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('filesystem',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if os.geteuid()!=0 or os.environ.get('INVARIANT_BUILD_CONTAINER')!='1':
        parser.error('Use the supplied disposable image builder.')
    args.output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='invariant-image-runtime-',dir='/build') as temporary:
        root=Path(temporary)/'root'
        try:
            extract(args.filesystem.resolve(strict=True),root)
            report,stamp,provenance,packages=inspect_tree(root)
            for name,data in (('managed-image.json',stamp),('managed-runtime-provenance.json',provenance),('packages.tsv',packages)):
                (args.output/name).write_bytes(data)
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            report={'passed':False,'error':str(error),'status':status_diagnostic(root)}
        (args.output/'image-runtime-verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2),flush=True)
        return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
