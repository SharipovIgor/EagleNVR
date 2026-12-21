"""Detect Coral's visible device nodes and verify real accelerator inference."""
import argparse
import ctypes
import os
from pathlib import Path
import re
import stat

USB_IDS={('1a6e','089a'),('18d1','9302')}
PCI='coral-pci'
USB='coral-usb'
CPU='cpu'
APEX=re.compile(r'apex_[0-9]+')


def delegate_library():
    # An explicitly installed runtime wins. The optional upstream testing
    # binary is downloaded only to this installation, never shipped by Eagle.
    try:
        ctypes.CDLL('libedgetpu.so.1')
        return 'libedgetpu.so.1'
    except OSError:
        path=Path(__file__).resolve().parents[1]/'coral/runtime-local/libedgetpu.so.1'
        if path.is_file():return str(path)
        return 'libedgetpu.so.1'


def usable(node):
    try:
        return stat.S_ISCHR(node.stat().st_mode) and os.access(node,os.R_OK|os.W_OK)
    except OSError:
        return False


def devices(sysroot=Path('/sys/bus/usb/devices'),devroot=Path('/dev'),check=usable):
    """Enumerate only Edge TPU nodes that this user can see, not other USB devices."""
    found=[]
    for node in sorted(devroot.glob('apex_*')):
        if APEX.fullmatch(node.name) and check(node):
            found.append((PCI,str(node)))
    for usb in sorted(sysroot.glob('*')):
        try:
            vendor=(usb/'idVendor').read_text().strip().lower()
            product=(usb/'idProduct').read_text().strip().lower()
            if (vendor,product) not in USB_IDS:continue
            bus,dev=int((usb/'busnum').read_text()),int((usb/'devnum').read_text())
            if not 1<=bus<=999 or not 1<=dev<=127:continue
            node=devroot/'bus'/'usb'/f'{bus:03d}'/f'{dev:03d}'
            if check(node):found.append((USB,str(node)))
        except (OSError,ValueError):continue
    return tuple(found)


def select(requested,loader,available=None):
    known=(CPU,USB,PCI)
    if requested not in (*known,'auto'):raise ValueError('Unknown AI backend')
    if requested!='auto':
        model=loader(requested)
        if requested!=CPU:model.warmup()
        return model,requested,''
    present={kind for kind,_ in (devices() if available is None else available)}
    failures=[]
    for backend in (PCI,USB):
        if backend not in present:continue
        try:
            model=loader(backend)
            model.warmup()
            return model,backend,''
        except (OSError,ValueError,RuntimeError,ImportError):
            failures.append(backend)
    warning='Fallback to CPU: '+', '.join(failures)+' initialization failed' if failures else 'CPU: no accessible Coral device'
    return loader(CPU),CPU,warning


def main():
    p=argparse.ArgumentParser(description='Run Eagle object detection once on a real Coral (no CPU fallback).')
    p.add_argument('--device',choices=['auto','usb','pci'],default='auto')
    a=p.parse_args()
    have=devices()
    print('Accessible Coral hardware:', ', '.join(sorted({kind for kind,_ in have})) or 'none',flush=True)
    wants={'usb':(USB,),'pci':(PCI,),'auto':(PCI,USB)}[a.device]
    options=tuple(x for x in wants if any(kind==x for kind,_ in have))
    if not options:
        p.exit(2,'No selected Coral device accessible; check USB/PCIe + host or container mapping.\n')
    try:ctypes.CDLL(delegate_library())
    except OSError:p.exit(2,'Edge TPU runtime is unavailable; install an authorized libedgetpu.so.1.\n')
    from .ai import Detector
    for backend in options:
        try:
            _,used,_=select(backend,Detector,have)
            print('Real Edge TPU object inference passed:',used,flush=True)
            return
        except (OSError,ValueError,RuntimeError,ImportError) as exc:
            print(backend+': '+type(exc).__name__,flush=True)
    p.exit(3,'Could not run Edge TPU inference on the selected hardware.\n')


if __name__=='__main__':
    main()
