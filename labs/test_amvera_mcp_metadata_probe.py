import http.client
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import amvera_mcp_metadata_probe as m

class TestProbe(unittest.TestCase):
    def run_case(self, mode):
        records=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_POST(self):
                q=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                records.append((q["method"],self.path,self.headers.get("Mcp-Session-Id"),
                                self.headers.get("MCP-Protocol-Version"),self.headers.get("Authorization")=="Bearer dummy-token"))
                method=q["method"]
                if mode=="redirect":
                    self.send_response(302);self.send_header("Location","https://invalid.example/");self.end_headers();return
                if method=="notifications/initialized":
                    self.send_response(202);self.send_header("Content-Length","0");self.end_headers();return
                if method=="initialize":
                    result={"protocolVersion":"2025-11-25","capabilities":{"tools":{}}}
                    if mode=="version":result["protocolVersion"]="2026-07-28"
                else:
                    result={"tools":[{"name":"downloadFiles","description":"DO NOT PRINT dummy-token",
                      "inputSchema":{"type":"object","properties":{"path":{"type":"string","description":"do not print","default":"private-value"},"fakeSecret":{"type":"string"}},"required":["path"]}}]}
                    if mode=="pagination":result["nextCursor"]="private-value"
                    if mode=="duplicate":result["tools"]*=2
                raw=json.dumps({"jsonrpc":"2.0","id":q["id"],"result":result}).encode()
                if mode=="malformed":raw=b'{"jsonrpc":"2.0","jsonrpc":"2.0"}'
                if mode=="large":raw=b" "*(m.MAX+1)
                if mode=="injection":raw=b'{"jsonrpc":"2.0","id":99,"method":"tools/call"}'
                media="application/json"
                if mode=="sse":
                    raw=b"event: message\ndata: "+raw+b"\n\n";media="text/event-stream"
                self.send_response(200);self.send_header("Content-Type",media);self.send_header("Content-Length",str(len(raw)))
                if method=="initialize":self.send_header("Mcp-Session-Id","synthetic-session")
                self.end_headers()
                try:self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError):pass
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            connect=lambda:http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=2)
            if mode in {"normal","sse"}:
                result=m.probe(connect,"dummy-token")
                self.assertTrue(result["schema_incomplete"])
                self.assertFalse(result["export_authorized"])
                for private in ("dummy-token","fakeSecret","private-value","DO NOT PRINT","synthetic-session"):
                    self.assertNotIn(private,json.dumps(result))
                self.assertEqual(result["input_schema"]["required"],["path"])
                self.assertEqual([x[0] for x in records],["initialize","notifications/initialized","tools/list"])
                self.assertEqual(records[2][2:4],("synthetic-session","2025-11-25"))
                self.assertTrue(all(x[4] and x[1]=="/mcp" for x in records))
            else:
                with self.assertRaises(m.Hold):m.probe(connect,"dummy-token")
                self.assertTrue(all(x[0] in {"initialize","notifications/initialized","tools/list"} for x in records))
                if mode in {"redirect","version"}:self.assertEqual(len(records),1)
        finally:server.shutdown();server.server_close();thread.join()
    def test_synthetic_local(self):
        for mode in ("normal","sse","redirect","pagination","duplicate","malformed","large","injection","version"):
            with self.subTest(mode=mode):self.run_case(mode)
    def test_forbidden(self):
        with self.assertRaises(m.Hold):m.exchange(lambda:self.fail("connection forbidden"),"dummy","tools/call",1)
    def test_non_interactive_reject(self):
        with self.assertRaises(m.Hold):m.main()
if __name__=="__main__":unittest.main()
