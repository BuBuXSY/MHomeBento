# SPDX-License-Identifier: GPL-3.0-or-later
import threading, unittest, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock
from worker import exact_once_session, guarded_client_type, power_transaction, Refused
import requests

URN="urn:miot-spec-v2:device:light:0000A001:example-light:1"
C={"owner_uid":"1234","home_id":"h1","did":"d1","model":"example.light.one","spec_type":URN,"power":[2,1],"confirmed_owned":True}
SPEC={"type":URN,"services":[{"iid":2,"type":"urn:miot-spec-v2:service:light:00007802:example:1","properties":[
    {"iid":1,"type":"urn:miot-spec-v2:property:on:00000006:example:1","format":"bool","access":["read","write"]}]}]}
ARGS={"did":"d1","siid":2,"piid":1}

class WorkerTests(unittest.TestCase):
    def api(self):
        a=Mock()
        a.get_homes_list.return_value=[{"id":"h1","uid":1234}]
        a.get_devices_list.return_value=[{"did":"d1","uid":1234,"home_id":"h1","model":C["model"],"spec_type":URN,"isOnline":True}]
        a.get_shared_devices_list.return_value=[]
        a.get_devices_prop.side_effect=[{**ARGS,"code":0,"value":False,"updateTime":900},{**ARGS,"code":0,"value":True,"updateTime":1001}]
        a.set_devices_prop.return_value={**ARGS,"code":0}
        return a
    def tx(self,a):
        return power_transaction(a,C,True,spec_fetch=lambda _:SPEC,clock=lambda:1000)
    def test_noninteractive_real_pilot_refused(self):
        proc=subprocess.run([sys.executable,"worker.py","--auth","/nonexistent/auth.json","--enrollment","/nonexistent/device.json","--owner-pilot","--power","on"],
                            input="",capture_output=True,text=True,timeout=5)
        self.assertEqual(proc.returncode,2)
        self.assertIn("real owner terminal",proc.stderr)
    def test_exact_one_write(self):
        a=self.api()
        self.assertEqual(self.tx(a),{"status":"readback_confirmed","sent":True})
        a.set_devices_prop.assert_called_once_with({**ARGS,"value":True})
    def test_shared_denied(self):
        a=self.api();a.get_shared_devices_list.return_value=[{"did":"d1"}]
        with self.assertRaises(Refused): self.tx(a)
        a.set_devices_prop.assert_not_called()
    def test_owner_mismatch_denied(self):
        a=self.api();a.get_homes_list.return_value=[{"id":"h1","uid":999}]
        with self.assertRaises(Refused):self.tx(a)
        a.set_devices_prop.assert_not_called()
    def test_stale_readback_ambiguous(self):
        a=self.api();a.get_devices_prop.side_effect=[{**ARGS,"code":0,"value":False,"updateTime":900},{**ARGS,"code":0,"value":True,"updateTime":901}]
        self.assertEqual(self.tx(a)["status"],"ambiguous")
        self.assertEqual(a.set_devices_prop.call_count,1)
    def test_code1_ambiguous_no_retry(self):
        a=self.api();a.set_devices_prop.return_value={**ARGS,"code":1}
        self.assertEqual(self.tx(a)["status"],"ambiguous")
        self.assertEqual(a.set_devices_prop.call_count,1)
    def test_timeout_ambiguous_no_retry(self):
        a=self.api();a.set_devices_prop.side_effect=TimeoutError()
        self.assertEqual(self.tx(a)["status"],"ambiguous")
        self.assertEqual(a.set_devices_prop.call_count,1)
    def test_transport_replacement_blocked(self):
        class Base:
            def __init__(self):self.session=requests.Session()
            def rotate(self):self.session=requests.Session()
        a=guarded_client_type(Base)()
        self.assertEqual(a.session.max_redirects,0)
        with self.assertRaises(Refused):a.rotate()
    def test_redirect_no_second_post(self):
        seen=[]
        class H(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                seen.append(self.path)
                self.send_response(307 if self.path=="/307" else 308 if self.path=="/308" else 200)
                if self.path in ("/307","/308"):self.send_header("Location","/resend")
                self.send_header("Content-Length","0")
                self.end_headers()
        server=ThreadingHTTPServer(("127.0.0.1",0),H)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            s=exact_once_session(requests.Session())
            for code in (307,308):
                with self.assertRaises(requests.exceptions.TooManyRedirects):
                    s.post(f"http://127.0.0.1:{server.server_port}/{code}",data=b"no secrets")
            self.assertEqual(seen,["/307","/308"])
            s.close()
        finally:
            server.shutdown();server.server_close();thread.join()
if __name__=="__main__":unittest.main()
