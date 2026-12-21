import io
import ssl
import unittest
from unittest.mock import Mock, patch

from eagle import whep


class Request:
    def __init__(self,path='/api/whep/cam1/sub',user='viewer',tls=True):
        self.path=path
        self.user=user
        self.connection=Mock(spec=ssl.SSLSocket) if tls else object()
        self.headers={'X-Camera-Panel':'1','Content-Type':'application/sdp','Content-Length':'6'}
        self.rfile=io.BytesIO(b'v=0\r\n\n')
        self.wfile=io.BytesIO()
        self.response_headers={}
    def reply(self,data,status):
        self.response=data
        self.status=status
    def send_response(self,status):self.status=status
    def send_header(self,key,value):self.response_headers[key]=value
    def end_headers(self):pass
    def send_data(self,status,body):self.status=status


class OriginError(Exception):
    pass


def origin(handler,required):
    assert required


class WhepProxy(unittest.TestCase):
    def setUp(self):
        whep.OWNERS.clear()
        flag=patch.object(whep,'webrtc_enabled',return_value=True)
        flag.start();self.addCleanup(flag.stop)
        self.addCleanup(whep.OWNERS.clear)

    def call(self,h,check=origin):
        return whep.handle(h,{'cam1':'synthetic'},check,OriginError)

    def test_https_origin_and_known_camera_before_signaling(self):
        with patch.object(whep,'upstream') as up:
            for h,check,status in [
                (Request(tls=False),origin,403),
                (Request(),Mock(side_effect=OriginError),403),
                (Request('/api/whep/cam2/sub'),origin,404),
            ]:
                self.call(h,check)
                self.assertEqual(h.status,status)
            up.assert_not_called()

    def test_resource_is_scoped_to_camera_and_same_account(self):
        remote='/ingest/cam1_sub/whep/951ef987-0123-4567-abcd-951ef987abcd'
        with patch.object(whep,'upstream',return_value=(201,{'Location':remote},b'v=0\r\n')) as up:
            offer=Request()
            self.call(offer)
            self.assertEqual(offer.status,201)
            self.assertEqual(offer.wfile.getvalue(),b'v=0\r\n')
            up.assert_called_once_with('POST','/ingest/cam1_sub/whep',b'v=0\r\n\n')
            loc=offer.response_headers['Location']
            wrong=Request(loc,user='another')
            self.call(wrong)
            self.assertEqual(wrong.status,404)
            same=Request(loc)
            self.call(same)
            self.assertEqual(same.status,204)
            up.assert_called_with('DELETE',remote)

    def test_wrong_upstream_location_does_not_become_client_resource(self):
        with patch.object(whep,'upstream',return_value=(201,{'Location':'http://outside.invalid/api'},b'v=0\r\n')):
            h=Request()
            self.call(h)
            self.assertEqual(h.status,502)
            self.assertNotIn('Location',h.response_headers)
