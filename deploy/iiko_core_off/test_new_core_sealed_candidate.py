import base64, tempfile, unittest, os, json
from pathlib import Path
import new_core_sealed_candidate as c

class TestWire(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            key=Path(d)/'key.pem';pub=Path(d)/'pub.pem'
            c.openssl('genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:4096','-out',key)
            pub.write_bytes(c.openssl('pkey','-in',key,'-pubout'))
            m={'nonce':'a'*64,'key_id':'b'*64}
            app=b'12345678-1234-1234-1234-123456789abc';api=b'X'*32;secret=b'S'*44
            prefix=c.DOMAIN+bytes.fromhex(m['nonce'])+bytes.fromhex(m['key_id'])
            data=prefix+app+api+len(secret).to_bytes(2,'big')+secret
            options=(' -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -pkeyopt rsa_mgf1_md:sha256'.split())
            cipher=c.openssl('pkeyutl','-encrypt','-pubin','-inkey',pub,*options,body=data)
            packet=c.sha(cipher)+' '+base64.b64encode(cipher).decode()
            self.assertEqual(c.parse_packet(packet),cipher)
            clear=c.openssl('pkeyutl','-decrypt','-inkey',key,*options,body=c.parse_packet(packet))
            self.assertEqual(c.decode_payload(clear,m),{'appId':app.decode(),'apiKey':api.decode(),'clientSecret':secret.decode()})
            with self.assertRaises(ValueError):c.parse_packet('0'*64+' '+packet.split()[1])
            with self.assertRaises(ValueError):c.decode_payload(clear,dict(m,nonce='0'*64))
            with self.assertRaises(ValueError):c.decode_payload(clear[:-1],m)
            with self.assertRaises(ValueError):c.decode_payload(clear+b'!',m)
            with self.assertRaises(ValueError):c.decode_payload(prefix+app+api+b'\x00\x01\x20',m)

    def test_atomic_no_replace(self):
        class FixtureWriter:
            @staticmethod
            def write(fd,name,raw,owner,permissions):
                f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,permissions,dir_fd=fd)
                with os.fdopen(f,'wb') as w: w.write(raw)
        with tempfile.TemporaryDirectory() as d:
            fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY)
            try:
                c.publish(FixtureWriter,fd,{'fixture':'one'},{'active':False})
                target=Path(d)/c.TARGET
                self.assertEqual(json.loads((target/'credentials.json').read_text()),{'fixture':'one'})
                self.assertEqual((target/'credentials.json').stat().st_mode & 0o777, 0o400)
                with self.assertRaises(ValueError):c.publish(FixtureWriter,fd,{'fixture':'two'},{'active':False})
                self.assertEqual(json.loads((target/'credentials.json').read_text()),{'fixture':'one'})
                self.assertEqual(os.listdir(d),[c.TARGET])
            finally:os.close(fd)

if __name__=='__main__':unittest.main()
