"""Fixed, checksum-verified local detector catalog."""
import hashlib, urllib.request, tempfile, os
from pathlib import Path
from . import state
ROOT=Path(__file__).resolve().parent/'models'
BASE='https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/vehicle-license-plate-detection-barrier-0106/FP16/vehicle-license-plate-detection-barrier-0106'
FILES={'xml':(325452,'b0a70cfc4ccbe85dd5ba5549c2d142d7f922a0a1116657cdcc9f48cb6afc7cc40a596a655b9e6566396c48b72232ff65'),'bin':(1286772,'0406e296c9822f4a5e8ee300ad40e5c0a0eeeaf9206f829556cb836cb8f10a4f8a4dd94d1bb16a60562bf1568fd12618')}
def path(ext):return ROOT/('plate-0106.'+ext)
def installed():
    return all(path(e).is_file() and path(e).stat().st_size==n and hashlib.sha384(path(e).read_bytes()).hexdigest()==h for e,(n,h) in FILES.items())
def catalog():
    from . import recognition
    cfg=state.policy()
    return [dict(id='mobilenet',name='MobileNet SSD COCO',version='V2',classes='People, vehicles, pets',hardware='CPU / Coral',installed=True,enabled=True,builtin=True),dict(id='plate-0106',name='OpenVINO License Plate Detector',version='0106 FP16',classes='Plate detection + local text recognition',hardware='CPU / OpenVINO',installed=installed(),enabled='license_plate' in cfg['labels'],builtin=False),dict(id='faces',name='YuNet + SFace',version='2023mar / 2021dec',classes='Local face detection and matching',hardware='CPU / OpenCV',installed=recognition.face_installed(),enabled='face' in cfg['labels'],builtin=True)]
def change(data):
    if data.get('id')!='plate-0106':raise state.Error('Unknown or built-in model.')
    action=data.get('action')
    if action in ('install','update'):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            for e,(n,h) in FILES.items():
                with urllib.request.urlopen(BASE+'.'+e,timeout=20) as r:content=r.read(n+1)
                if len(content)!=n or hashlib.sha384(content).hexdigest()!=h:raise state.Error('Model checksum verification failed.')
                (Path(tmp)/e).write_bytes(content)
            for e in FILES:os.replace(Path(tmp)/e,path(e))
    elif action=='remove':
        if 'license_plate' in state.policy()['labels']:raise state.Error('Disable License Plates and save settings first.')
        for e in FILES:path(e).unlink(missing_ok=True)
    else:raise state.Error('Unknown model action.')
    return catalog()
