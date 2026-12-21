import tempfile
import unittest
from pathlib import Path
from eagle import coral,state

class CoralTests(unittest.TestCase):
    def test_port_scan_filters_non_coral_usb_and_inaccessible_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            sys=root/'sys';dev=root/'dev';dev.mkdir();sys.mkdir()
            (dev/'apex_0').touch()
            for i,(vendor,product,num) in enumerate([('18d1','9302','8'),('1a6e','089a','4'),('1234','9999','9')]):
                d=sys/str(i);d.mkdir()
                for name,value in [('idVendor',vendor),('idProduct',product),('busnum','1'),('devnum',num)]:
                    (d/name).write_text(value)
            visible=coral.devices(sys,dev,lambda p:p.name!='004')
            self.assertEqual(visible,((coral.PCI,str(dev/'apex_0')),(coral.USB,str(dev/'bus/usb/001/008'))))

    def test_auto_verifies_inference_and_tries_usb_when_pcie_fails(self):
        calls=[]
        class Dummy:
            def __init__(self,name):self.name=name;calls.append(name)
            def warmup(self):
                calls.append(self.name+' warmup')
                if self.name==coral.PCI:raise RuntimeError('unavailable')
        _,used,note=coral.select('auto',Dummy,[(coral.PCI,'mock'),(coral.USB,'mock')])
        self.assertEqual(used,coral.USB)
        self.assertEqual(calls,[coral.PCI,coral.PCI+' warmup',coral.USB,coral.USB+' warmup'])

    def test_no_hardware_starts_cpu_only(self):
        calls=[]
        _,used,note=coral.select('auto',lambda name:calls.append(name),[])
        self.assertEqual(used,'cpu');self.assertEqual(calls,['cpu'])
        self.assertIn('no accessible Coral',note)
        self.assertEqual(state.DEFAULT['engine'],'auto')

    def test_explicit_accelerator_does_not_mask_failure(self):
        class Broken:
            def __init__(self,engine):pass
            def warmup(self):raise RuntimeError('hardware failed')
        with self.assertRaises(RuntimeError):coral.select(coral.USB,Broken,[])

if __name__=='__main__':unittest.main()
