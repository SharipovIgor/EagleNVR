#!/usr/bin/env python3
"""Offline release builder and verifier. No publication or root actions."""
import argparse
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile

MANIFEST = 'SOURCE-SHA256SUMS'
VERSION = re.compile(r'v(\d+\.\d+\.\d+)')
ROOT = set("""README.md README-EAGLE.md README-LXC.txt INSTALL.md NOTICE-RELEASE.md
RELEASE-STATUS.md SMALL-LXC.md STAGE2-TEST.md AI-MOTION-TEST.md VERSION .gitignore
SOURCE-SHA256SUMS release_tools.py credentials.py deploy.py discovery_onvif.py
eagle-host.py eaglectl.py install-from-github.sh install-lxc.sh install-mediamtx.sh
install-services.sh install.sh launch.sh manage.py proxmox-coral-device.sh
proxmox-install.sh requirements-ai.txt restore.sh rtp_publish.py security_center.py
setup-ai.sh start.sh stream_metrics.py system-netctl.py system_network.py
test_411.py test_412.py test_413.py test_eagle.py test_gateway.py test_panel.py
test_release.py universal.py upgrade.sh bridge.py web.html web.py""".split())
ASSETS = set("""bin/LICENSE bin/LICENSE-mediamtx bin/mediamtx bin/mediamtx.yml
coral/99-eagle-coral.rules coral/GASKET-LICENSE coral/README.md
coral/UPSTREAM-TEST-LICENSE.txt coral/gasket-driver-5815ee3908a46a415aac616ac7b9aedcb98a504c.tar.gz
coral/gasket-driver.sha256 coral/kit.sha256 coral/testing-runtime.sha256
eagle/models/LICENSE eagle/models/coco_labels.txt eagle/models/plate-0106.bin
eagle/models/plate-0106.xml eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite
eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite
webssh/LICENSE-addon-fit webssh/LICENSE-websockets webssh/LICENSE-xterm
webssh/websockets-16.0-py3-none-any.whl""".split())
CODE_DIRS = {'eagle','host','systemd','tests','updates','webssh','benchmarks','coral'}
EXT = {'.py','.js','.cjs','.css','.sh','.service','.timer','.in','.svg','.webmanifest'}
SAFE = re.compile(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*')
DIGEST = re.compile(r'([0-9a-f]{64})  (.+)')

def permitted(name):
    path = PurePosixPath(name)
    if not SAFE.fullmatch(name) or '..' in path.parts or '.' in path.parts:
        return False
    if name in ROOT or name in ASSETS:
        return True
    return (len(path.parts) == 2 and path.parts[0] in CODE_DIRS
            and path.suffix in EXT and not path.name.startswith('.'))

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def listing(root):
    names = []
    for p in root.rglob('*'):
        name = p.relative_to(root).as_posix()
        if p.is_symlink(): raise ValueError('Symlink forbidden: '+name)
        if p.is_dir(): continue
        if not p.is_file() or not permitted(name):
            raise ValueError('Unapproved release file: '+name)
        if name != MANIFEST: names.append(name)
    return sorted(names)

def verify(root):
    expected={}
    for line in (root/MANIFEST).read_text().splitlines():
        m=DIGEST.fullmatch(line)
        if not m or not permitted(m[2]) or m[2]==MANIFEST or m[2] in expected:
            raise ValueError('Invalid release manifest')
        expected[m[2]]=m[1]
    if not expected or set(expected)!=set(listing(root)):
        raise ValueError('Release file list differs from manifest')
    for name,digest in expected.items():
        if sha(root/name)!=digest: raise ValueError('Checksum mismatch: '+name)
    return expected

def archive_extract(raw, dest, prefix=None):
    # Validate *all* tar members before creating anything. Never follow links.
    with tarfile.open(fileobj=raw, mode='r:*') as tar:
        seen=set()
        for m in tar.getmembers():
            name=m.name.rstrip('/')
            if prefix:
                if name==prefix and m.isdir(): continue
                if not name.startswith(prefix+'/'): raise ValueError('Unexpected archive root')
                name=name[len(prefix)+1:]
            if name in seen or not SAFE.fullmatch(name) or '..' in PurePosixPath(name).parts:
                raise ValueError('Unsafe or duplicate archive member')
            seen.add(name)
            if not (m.isdir() or m.isfile()): raise ValueError('Unsupported archive member')
            if m.isfile() and not permitted(name): raise ValueError('Unapproved archive member: '+name)
        # filter=data is available under supported Debian Python; manual copying
        # also lets us avoid links, ownership and mode changes from tar metadata.
        for m in tar.getmembers():
            if not m.isfile(): continue
            name=m.name[len(prefix)+1:] if prefix else m.name
            p=dest/name
            p.parent.mkdir(parents=True,exist_ok=True)
            with tar.extractfile(m) as src,p.open('xb') as out: shutil.copyfileobj(src,out)
            p.chmod(0o755 if m.mode&0o111 else 0o644)

def build(repo, output, ref):
    # Source is a committed tree only, never a mutable working checkout.
    commit=subprocess.check_output(['git','-C',str(repo),'rev-parse','--verify',ref+'^{commit}'],text=True).strip()
    raw=subprocess.check_output(['git','-C',str(repo),'archive','--format=tar',commit])
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        archive_extract(io.BytesIO(raw),root)
        version=(root/'VERSION').read_text().strip()
        match=VERSION.fullmatch(version)
        if not match: raise ValueError('Invalid release VERSION')
        rel='eagle-ai-nvr-'+match[1]+'-lxc'
        artifact=output/(rel+'.tar.gz')
        checksum=output/(artifact.name+'.sha256')
        paths=[artifact,checksum,output/'proxmox-install.sh',output/'proxmox-coral-device.sh',output/'install-from-github.sh']
        if any(p.exists() for p in paths): raise ValueError('Release artifacts already exist; choose empty output')
        (root/MANIFEST).write_text(''.join(f'{sha(root/name)}  {name}\n' for name in listing(root)))
        verify(root)
        with tarfile.open(artifact,'w:gz') as tar:
            tar.add(root,arcname=rel)
        checksum.write_text(f'{sha(artifact)}  {artifact.name}\n')
        for name in ('proxmox-install.sh','proxmox-coral-device.sh'):
            shutil.copy2(root/name,output/name)
        template=(root/'install-from-github.sh').read_text()
        if template.count('@RELEASE_VERSION@')!=1 or template.count('@RELEASE_CHECKSUMS@')!=1:
            raise ValueError('Bootstrap template placeholders missing')
        pins='\n'.join(f'{sha(p)}  {p.name}' for p in paths[:4])
        bootstrap=template.replace('@RELEASE_VERSION@',version).replace('@RELEASE_CHECKSUMS@',pins)
        paths[-1].write_text(bootstrap);paths[-1].chmod(0o755)
        # Verify extracted archive independently of staged source.
        checked=root.parent/(root.name+'-checked')
        checked.mkdir()
        try:
            with artifact.open('rb') as f: archive_extract(f,checked,rel)
            verify(checked)
        finally: shutil.rmtree(checked)
        print('Built verified artifacts from',commit,'in',output)

def interface_network(rows):
    candidates=[]
    for row in rows:
        for a in row.get('addr_info',[]):
            if a.get('family')!='inet' or a.get('scope')!='global':continue
            try:
                ip=ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
            except (ValueError,KeyError):continue
            if ip.network.prefixlen>=8 and not (ip.ip.is_loopback or ip.ip.is_link_local or ip.ip.is_multicast or ip.ip.is_unspecified):
                candidates.append(str(ip.network))
    if len(candidates)!=1:
        raise ValueError('Interface must have exactly one usable global IPv4 address before installation')
    return candidates[0]

def network(interface):
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,15}',interface):raise ValueError('Invalid interface')
    raw=subprocess.check_output(['/usr/sbin/ip','-j','-4','addr','show','dev',interface],timeout=5)
    return interface_network(json.loads(raw))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    v=sub.add_parser('verify');v.add_argument('directory',type=Path)
    b=sub.add_parser('build');b.add_argument('output',type=Path);b.add_argument('--ref',default='HEAD')
    n=sub.add_parser('network');n.add_argument('interface')
    a=parser.parse_args()
    if a.command=='network': print(network(a.interface))
    elif a.command=='verify': verify(a.directory.resolve());print('Release files and digests verified.')
    else: build(Path(__file__).resolve().parent,a.output.resolve(),a.ref)
if __name__=='__main__':
    main()
