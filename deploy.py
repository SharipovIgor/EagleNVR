"""Migrate the supported Camera Gateway layouts to Eagle AI NVR."""
import contextlib
import hashlib
import ipaddress
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parent
ORIGINAL = {'README-EAGLE.md': ['2c4fe771c6ba6e5f0d403b0ad3aa9f875fca3f523e5f939a6df46281494baffb',
                     'abc02e71de30b9a6de050227e08ef11c73a250480b3e34f81bebbe188bd441c3',
                     'ee12c20b2d96b50050aef45b6597943c0cce943be4275acf6c45f3fb7f17c2b1',
                     'd16431ce65176babc317d14a4fd7f15dc433a17d315daf93e023e10475a8f22a',
                     '8283b283cba8fc739f2b16155da026abd2ae5ed724f8e043372cc858a1f4ee82',
                     '957a72fa23197a84c019701fd102ad2d16df2885c2b08eda7c90d157ba50b0bd',
                     'f25a4eb2db0d276996c2f01305b63ba4a7283eff1c8377d4faccc0fcc5d83589'],
 'README.md': ['241058bb754dd885c754d670a44409a5f2f447b1483f53dabe0e82e865a27d7f'],
 'deploy.py': ['880ccda1f72f3b14f0a363ba9c96fd6901fc893aa66434ab3b6d0e1f65a09c8b',
               'b8a61df0fac13983ad5eccd189b68c87b5b0122291c0dfb8141ebf2848b15ff0',
               '5d638b5268759f3c1792a1f4bf1e5b82bc5a9aabcebca011c402c8d17f4f8040',
               'c3dbbbf7b37aafbac2839034408ce81b9db54c56fe89d1e01a9ea0d4079e559c',
               '8e089c7d0d09e9ae6be5f4ab43a11b3f00736284fae750d8b0c8b21385821e7e',
               'c8621a60017a67108a0b9871bbec1e3d27cce036801f68d756d64c14253f8e36',
               '642387fb4c6311d57d14913e520e1a14e6e1408a11070cce68c47ee2e3a28c86',
               '6667cc9f81169bbdb56dacdf57b63ca9502d13015413609336fcbb75a2cb339e'],
 'eagle/api.py': ['34018f13e22738f94713d5832c7d4144f8440af4761e0691d2b90e05067112e8'],
 'eagle/app.css': ['f43e6228095971b86caef90290f60ef9c8705bdf3b622b69b807b422040ac895',
                   'c8ce46a2c5ae82b5b992ddb316dd51d55ec439033fadc40fc1eb8da50d1caa25',
                   '8e3428c7c7669049b6ceb54e3d563fdd074eaac8fefc915c52b0fc48abc6be3b'],
 'eagle/app.js': ['61f052c90c03a167ce38fc3cca6ec8deefab3177c32aaeebc9c8974e27e03383',
                  '086838a569bdd3aae9044b2840475937887ea9583dc78fa1b537e412ad4c4278'],
 'eagle/backup.py': ['4a3011d8eee13228c6669af98949b0d5188aaeff9a3152de3ec9905d431f0ff7'],
 'eagle/eagle.svg': ['9736059a3c08829f2ca8253c1452fd8352572e3c34c67fb18de42ffa88896c84'],
 'eagle/link.py': ['7c359ac7acb290ef1a6117b6ec81394cab34ccd2930f1993c4b8f2cd46c9fddf'],
 'eagle/media.py': ['f9331ca9730a616f88276cf9b34aad0b53dda5208c60070a3cd13a5a2178ec16'],
 'eagle/onvif.py': ['3b0c49f44c63fb638eb2d746e7611d5b742f3cffadcc9e8193dbe38f95590f2f',
                    '89f99556d82c7161bc4a0ae50180074babaccd84bd657653c99e0af67ce3fe04'],
 'eaglectl.py': ['6e610544e7c8cf8e5638113f9d1df26ab2a06b9609888ecdaa63e255b595d3dd'],
 'install.sh': ['1164b485ddfec21ba4351c15d6880eabe0627134637f88f032ef08aa6d8e5ce1',
                'b1a1dfe6d09b564f21516b9a2cef2552b99f1068925dc539b488346ed9c7210f'],
 'launch.sh': ['509744baeab588196db66b71de970e22e6a5ca79419d515fda40e2c03813830f'],
 'rtp_publish.py': ['30cff1f2e0969e5c089e38de5c0ca23a29e345ef6adb6b71baa67dcda7e8d5e0'],
 'security_center.py': ['0ad58ff35e0efd4b867bc964cd53a47fd8e647b92713026c1d55460153b05bb5',
                        '99f889a5a9e18dcfea03bbf7fa369e440de9b8a811458bc8f53f0213d3a827f1'],
 'start.sh': ['c62b285df8996fda06839503a45a2bd65cdcb71b8f27a6c597a06d4bff7743bd'],
 'system_network.py': ['564cf4e4f39521ee5d7712b31b5c4196e3b2f81ac37e4bffa68734719d1d73bd'],
 'test_gateway.py': ['16858aeef43f98c55d4c270ed16f0f97495afd1e850a4ea2bf92045cf1be986d'],
 'universal.py': ['cb5d5e6ab1d387fa26ebde8c38b52f65d6fc8d8f9f4b1434a99bfed20d63d85e',
                  'ce877dcb99196d0aab9a5b738863b8c0d1282d73624b75dc06cbc6caf4aff739',
                  '4a16d6d709a77b0336c58e9b9798c525a3d308eb5c98876141f4ae4b7b72299b',
                  'aed0336bb379d46de53880fa2f1eec91274548b8c3c2a29c50655dedcffed240'],
 'upgrade.sh': ['38dce437fbd734f7ddc940a5d7e79d6fd106c4ea762c11cbd808fbc3fd68a3df'],
 'web.html': ['a727ad1141dc22dec4019243d6dd64d87181113d0c6561423d3969f77c3d71c0',
              'e82ec711e76e69c868ac5ee343d27465cb916bbca81955d6942e8f05cce38300',
              'a45008c4f5f892a2817cade010cd42727cbd174e13a59305817ea1ec1391b947',
              'e4d84c50973bca730966f01fc1277b3424a9cc544022cb6de2a530076fc7621b',
              '24d08240bd2d38ecc267769a84d677dc19b1937a0fea99cb17542bc8bdaac151',
              '3ea4f6f8724468145aae91023df1f0b43cb75bbc547cc2cd73c4f18d0962676f',
              '83b77bb3c787ba99402d8048bbb4e92e69ae28d91d65e139e471eee2356e0e7b',
              'f5c9cd30a885cacc258e536e9213b3a74c2c618d2e3b76303fbf6bc761d046f4',
              '0643d333e65bbd96592e51345603bc65bca69fe499e20803183c3437a3403a7e'],
 'web.py': ['14b92dd3ff5fc284ad3f5daa48f7ec14c3e9fdfb248221f881dbc934614f197d',
            '7118b73387cad275b9c2e35cd5d7dd8fa0788ecc892518d7f1020f4d8f681fc6',
            '9af16520e6d67dd84423fe4994a2818495ce9e27c07f8fe659dc01da8526fce7',
            'cd8db54dcd6d24e1b1cb4a0b12badb7f63ba736058b4c13e69f28510b7863c76',
            '6d4731a41369ddd2f9a7039af6ed26cd27febce54fe8fa0d94ad9e51e10e9b85',
            'c90ece6de14f7ae6c6c85aab2e18953757b1b9200947975ba4a90e68f610f231',
            '47d0a393909301022eefbfa80f2af484ecac62e5556b890d787b0531866738c7',
            'c37b5d30a90ec21f3682d6cd5939b43da49753dd0727367b867588c07a0b15b1']}
ORIGINAL.setdefault('web.py', []).append('58f829cde65a35dc9ffac7caece680daf1ea8e2c9912b8f20e8b04462d2aae9b')
ORIGINAL.setdefault('system_network.py', []).append('df17534e5f7e4c196946f0fc6e8d6a3e88a2d1af757828e127384000b7d2dca8')
ORIGINAL.setdefault('eagle/linux_auth.py', []).append('d810ec7a6fab3cd72202395d1fd8dbb446d3061e696ba6694a4e157a340a370c')
ORIGINAL.setdefault('web.html', []).append('a672c66a9382b9bf2f389592adf9d7dcc6a60df4f600f3e30618cd6474a62fe6')
ORIGINAL.setdefault('eagle/api.py', []).append('cea4203c2facb027c9301ce65255f8d487d8adf3eb641cd23879c8ed58ee65ce')
ORIGINAL.setdefault('eagle/app.css', []).append('b9137e54883ff59d4877ec55dac9db994950b652a65ec7c3b010c6c8e2124dff')
ORIGINAL.setdefault('eagle/app.js', []).append('8cde8461b9d4fddf8fe30f9e884507ac0275a7e03f0bf3339962383bd838e9f0')
ORIGINAL.setdefault("deploy.py", []).append("86be0fb6022f2d8f56f9771a0b5f2957a5ddeaa0f15c99dc21a0d4b90c5cb144")
FILES = ['eagle/transport.py','eagle/whep.py','eagle/session.py', 'eagle/nas.py', 'host/worker.py', 'host/install.sh', 'host/install-login.sh', 'test_411.py'] + ['web.py','system_network.py','eagle/linux_auth.py','eagle-host.py','test_release.py','test_gateway.py',
 'web.html',
 'start.sh',
 'launch.sh',
 'security_center.py',
 'rtp_publish.py',
 'universal.py',
 'deploy.py',
 'upgrade.sh',
 'install.sh',
 'restore.sh',
 'setup-ai.sh',
 'eaglectl.py',
 'bin/mediamtx',
 'bin/LICENSE-mediamtx',
 'README-EAGLE.md',
 'test_eagle.py',
 'eagle/__init__.py',
 'eagle/ai.py',
 'eagle/api.py',
 'eagle/app.css',
 'eagle/app.js',
 'eagle/backup.py',
 'eagle/eagle.svg',
 'eagle/manifest.webmanifest',
 'eagle/media.py',
 'eagle/models/LICENSE',
 'eagle/models/coco_labels.txt',
 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess.tflite',
 'eagle/models/ssd_mobilenet_v2_coco_quant_postprocess_edgetpu.tflite',
 'eagle/runtime.py',
 'eagle/state.py',
 'eagle/sw.js',
 'updates/__init__.py','updates/releases.py','VERSION',
 'updates/camera-gateway-updates.service.in',
 'updates/camera-gateway-updates.socket.in',
 'updates/install-service.sh',
 'updates/updates.css',
 'updates/updates.js',
 'updates/worker.py',
 'webssh/LICENSE-addon-fit',
 'webssh/LICENSE-websockets',
 'webssh/LICENSE-xterm',
 'webssh/__init__.py',
 'webssh/addon-fit.js',
 'webssh/terminal.css',
 'webssh/terminal.js',
 'webssh/terminal.py',
 'webssh/websockets-16.0-py3-none-any.whl',
 'webssh/xterm.css',
 'webssh/xterm.js',
 'eagle/onvif.py',
 'eagle/link.py',
 'eagle/commission.py']

def ensure_tls(dest):
    folder=dest/'tls'
    folder.mkdir(exist_ok=True,mode=0o700)
    cert,key=folder/'server.crt',folder/'server.key'
    if not cert.exists() and not key.exists():
        names={'localhost', socket.gethostname(), socket.getfqdn()}
        san=['DNS:'+name for name in sorted(names) if re.fullmatch(r'[a-zA-Z0-9.-]+',name)]
        addresses=[]
        with contextlib.suppress(OSError,subprocess.SubprocessError):
            addresses=subprocess.check_output(['/bin/hostname','-I'],text=True,stderr=subprocess.DEVNULL,timeout=3).split()
        for ip in addresses:
            with contextlib.suppress(ValueError):
                san.append('IP:'+str(ipaddress.ip_address(ip)))
        with tempfile.TemporaryDirectory(dir=folder) as d:
            subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:3072','-sha256',
                '-days','365','-nodes','-subj','/CN=Eagle AI NVR','-addext','subjectAltName='+','.join(san),
                '-keyout',d+'/key','-out',d+'/cert'],check=True,stderr=subprocess.DEVNULL)
            os.rename(d+'/key',key)
            os.rename(d+'/cert',cert)
        print('Created a local self-signed certificate. Verify its fingerprint out of band.')
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
    subprocess.run(['/usr/bin/openssl','x509','-noout','-sha256','-fingerprint','-in',str(cert)],check=True)


def running(dest,kind):
    try:
        pid=int((dest/(kind+'.pid')).read_text().strip())
        if pid<=1:return
        proc=Path('/proc')/str(pid)
        if proc.stat().st_uid!=os.getuid() or (proc/'cwd').resolve()!=dest:return
        args=(proc/'cmdline').read_bytes().decode().strip('\0').split('\0')
        exe=(proc/'exe').resolve(strict=True)
        python=bool(re.fullmatch(r'python3(?:\.\d+)?',exe.name))
        if kind=='web':
            if not python or (dest/args[-1]).resolve()!=dest/'web.py':return
        elif not ((python and args[-2:]==['eaglectl.py','run']) or
                  (exe==dest/'bin/mediamtx' and (dest/args[-1]).resolve()==dest/'mediamtx.yml')):return
        env=dict(x.split('=',1) for x in (proc/'environ').read_text().split('\0') if '=' in x)
        return pid,env
    except (ValueError,OSError):
        return


def stop(dest,kind,old):
    import select
    fd=os.pidfd_open(old[0])
    try:
        if running(dest,kind)!=old:raise RuntimeError(kind+' process changed. No signal sent.')
        signal.pidfd_send_signal(fd,signal.SIGINT if kind=='gateway' else signal.SIGTERM)
        if not select.select([fd],[],[],25)[0]:raise RuntimeError('Timeout stopping '+kind)
    finally:os.close(fd)


def start(dest,kind,env):
    cmd=['/usr/bin/python3','-u','web.py'] if kind=='web' else ['./start.sh']
    with (dest/(kind+'.log')).open('ab') as log:
        p=subprocess.Popen(cmd,cwd=dest,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    (dest/(kind+'.pid')).write_text(str(p.pid)+'\n')
    return p


def healthy(dest,kind,env,p):
    import json
    port=int(env.get('WEB_HTTPS_PORT','8443')) if kind=='web' else (8554 if env.get('EAGLE_MEDIA_MODE')=='unified' else 18554)
    host=env.get('WEB_BIND','0.0.0.0') if kind=='web' else '127.0.0.1'
    if host=='0.0.0.0':host='127.0.0.1'
    for _ in range(75):
        time.sleep(.25)
        if p.poll() is not None:break
        try:
            with socket.create_connection((host,port),timeout=.5) as s:
                if kind=='web':
                    with ssl._create_unverified_context().wrap_socket(s,server_hostname=host) as tls:
                        tls.settimeout(2)
                        tls.sendall(b'GET /manifest.webmanifest HTTP/1.0\r\nHost: localhost\r\n\r\n')
                        if b' 200 ' not in tls.recv(1024):continue
                else:
                    status=json.loads((dest/'eagle-status.json').read_bytes())
                    cfg=json.loads((dest/'eagle.json').read_bytes()) if (dest/'eagle.json').exists() else {}
                    if not status.get('ingest') or time.time()-status.get('at',0)>4:continue
                    if cfg.get('rtsp',True) and not status.get('public'):continue
            print(kind,'ready, port',port,flush=True)
            return
        except (OSError,ValueError):pass
    raise RuntimeError('Startup failed. Check '+kind+'.log')


def main(dest,uid,mode):
    data={name:(BASE/name).read_bytes() for name in FILES}
    if os.getuid()==0:
        account=pwd.getpwuid(uid)
        os.initgroups(account.pw_name,account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(uid)
        os.environ.update(HOME=account.pw_dir,USER=account.pw_name)
    if os.getuid()!=uid or not uid:raise SystemExit('Use the unprivileged VMS owner.')
    os.umask(0o077)
    os.chdir(dest)
    if not all((dest/n).is_file() for n in ('cameras.json','credentials.py','bridge.py','system_network.py','mediamtx.yml')):
        raise SystemExit('Incomplete gateway directory.')
    if not os.access(dest,os.W_OK):raise SystemExit('VMS owner cannot write here.')
    if sys.version_info<(3,10):raise SystemExit('Python 3.10+ required.')
    try:import cryptography,yaml
    except ImportError:raise SystemExit('Install python3-cryptography and python3-yaml first.')
    if os.uname().machine!='x86_64':raise SystemExit('The included media server requires Linux x86_64.')
    cfg=yaml.safe_load((dest/'mediamtx.yml').read_text())
    if (not isinstance(cfg,dict) or cfg.get('authMethod','internal')!='internal' or
        cfg.get('rtspEncryption','no') not in ('no',False) or not str(cfg.get('rtspAddress',':8554')).endswith(':8554') or
        not any(p.get('action')=='read' for u in cfg.get('authInternalUsers',[]) for p in u.get('permissions',[]))):
        raise SystemExit('Review the existing RTSP listener and permitted readers before upgrading.')
    for name,content in data.items():
        path=dest/name
        if path.is_symlink() or path.parent.resolve()!=path.parent:raise SystemExit('Refusing symlink: '+name)
        if name.endswith('.py'):compile(content,name,'exec')
        if path.exists() and path.read_bytes()!=content and hashlib.sha256(path.read_bytes()).hexdigest() not in ORIGINAL.get(name,[]):
            raise SystemExit('Local changes in '+name+'. No overwrite. Merge before continuing.')
    if any((dest/n).is_symlink() for n in ('tls','tls/server.key','tls/server.crt','gateway.pid','web.pid','web.log','gateway.log')):
        raise SystemExit('Check existing TLS, PID or log symlinks.')
    cert,key=dest/'tls/server.crt',dest/'tls/server.key'
    if cert.exists()!=key.exists():raise SystemExit('Incomplete TLS certificate/key pair.')
    if cert.exists():ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
    if mode=='check':
        print('Compatible installation:',dest)
        return
    current={k:running(dest,k) for k in ('web','gateway')} if mode=='full' else {}
    if current and not all(current.values()):
        raise SystemExit('Could not verify both launcher processes. Use --files-only for stopped or supervised installations.')
    ensure_tls(dest)
    backup=Path(tempfile.mkdtemp(prefix='.before-eagle-',dir=dest))
    print('Backup:',backup,flush=True)
    changed=[];stopped=[];started={}
    try:
        for kind,old in current.items():
            stop(dest,kind,old)
            stopped.append(kind)
        for name,content in data.items():
            target=dest/name
            if target.exists() and target.read_bytes()==content:continue
            target.parent.mkdir(exist_ok=True,mode=0o750,parents=True)
            if target.is_file():
                (backup/name).parent.mkdir(exist_ok=True,parents=True)
                shutil.copy2(target,backup/name)
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
                f.write(content)
                os.fchmod(f.fileno(),0o750 if name.endswith('.sh') or name in ('web.py','eaglectl.py','bin/mediamtx') else 0o640)
            os.replace(f.name,target)
            changed.append(name)
        for kind in reversed(stopped):
            env=current[kind][1]
            started[kind]=start(dest,kind,env)
            healthy(dest,kind,env,started[kind])
    except BaseException:
        for kind,p in started.items():
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=25)
        for name in reversed(changed):
            if (backup/name).is_file():shutil.copy2(backup/name,dest/name)
            else:(dest/name).unlink()
        for kind in reversed(stopped):start(dest,kind,current[kind][1])
        print('Rolled back application files. Verify service status.',flush=True)
        raise
    if mode=='files':print('Files updated. Start both components with your supervisor or ./launch.sh.')
    else:print('Eagle AI NVR ready.')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),int(sys.argv[2]),sys.argv[3])
