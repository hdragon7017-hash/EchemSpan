import hashlib
import io
import json
import unittest
import zipfile

import check_release_privacy as audit


class Privacy(unittest.TestCase):
    def test_profiles(self):
        sample = 'X:' + '/Users/' + 'Synthetic/person.txt'
        for enc in ['utf8', 'utf-16-le']:
            self.assertTrue(audit.inspect_bytes(sample.encode(enc), (), True))
        self.assertTrue(audit.inspect_bytes(b'user' + b'@private.invalid', ()))
        self.assertFalse(audit.inspect_bytes(b'bot@users.noreply.github.com', ()))
        self.assertTrue(audit.inspect_bytes(b'test-value', (b'value',)))

    def test_import_addresses_do_not_mask_mail(self):
        image = b'MZ' + audit.IMPORT_RUN
        self.assertTrue(audit.MAIL.search(image.replace(b'\0', b'')))
        self.assertFalse(audit.inspect_bytes(image, (), True))
        for enc in ('utf8', 'utf-16-le'):
            address = ('person' + '@private.invalid').encode(enc)
            for data in (address + b' ' + image, image + b' ' + address,
                         image.replace(b'imm32.dll', address)):
                self.assertTrue(audit.inspect_bytes(data, (), True))
        self.assertTrue(audit.inspect_bytes(image.replace(b'ole32.dll', b'other.dll'), (), True))

    def test_relocated_import_names_require_correct_descriptors(self):
        self.check_import_descriptors(False)

    def test_winhttp_imports_still_detect_real_addresses(self):
        self.check_import_descriptors(True)

    def check_import_descriptors(self, winhttp):
        import struct
        image = bytearray(1536)
        image[:2] = b'MZ'
        struct.pack_into('<I', image, 60, 64)
        struct.pack_into('<4sHH', image, 64, b'PE\0\0', 0x8664, 1)
        struct.pack_into('<H', image, 84, 240)
        image[88:90] = b'\x0b\x02'
        start = 0x6e6000
        struct.pack_into('<II', image, 88+120, start, 1024)
        struct.pack_into('<8sIIII', image, 328, b'.idata', 1024, start, 1024, 512)
        offset = 512
        base = 16 if winhttp else 15
        if winhttp:
            previous = b'api-ms-win-core-winrt-error-l1-1-0.dll\0\0'
            prefix = previous + struct.pack('<I', start+20*16)*3
            struct.pack_into('<I', image, 512+20*10+12, start+424)
            image[936:948] = b'WINHTTP.dll\0'
            struct.pack_into('<I', image, 512+20*15+12, start+offset-len(prefix))
            image[1024-len(prefix):1024] = prefix
        for i, name in enumerate([b'dwmapi.dll', b'gdi32.dll', b'imm32.dll', b'msimg32.dll', b'ole32.dll']):
            struct.pack_into('<I', image, 512+(base+i)*20+12, start+offset)
            data = name + b'\0'*(4-len(name)%4) + struct.pack('<I', start+(base+1+i)*20)*(13, 3, 1, 3, 0)[i]
            image[512+offset:512+offset+len(data)] = data
            offset += len(data)
        raw = bytes(image)
        self.assertTrue(audit.MAIL.search(raw.replace(b'\0', b'')))
        self.assertFalse(audit.inspect_bytes(raw, (), True))
        for index in (64, 208, 328, 824, 1024, 1036) + ((724, 844, 936, 1012) if winhttp else ()):
            broken = bytearray(raw)
            broken[index] ^= 1
            self.assertEqual(audit.separate_import_addresses(bytes(broken)), bytes(broken))
        for enc in ('utf8', 'utf-16-le'):
            email = ('person' + '@private.invalid').encode(enc)
            self.assertTrue(audit.inspect_bytes(raw + b' ' + email, (), True))

    def test_runtime_table_boundaries_preserve_real_addresses(self):
        import struct
        image = bytearray(1024)
        image[:2] = b'MZ'
        struct.pack_into('<I', image, 60, 64)
        struct.pack_into('<4sHH', image, 64, b'PE\0\0', 0x8664, 3)
        struct.pack_into('<H', image, 84, 240)
        image[88:90] = b'\x0b\x02'
        struct.pack_into('<II', image, 88 + 136, 0x680000, 24)
        for i, (name, rva, size, pos) in enumerate([
                (b'.text', 0x2e6000, 0x2000, 512),
                (b'.pdata', 0x680000, 24, 640),
                (b'.xdata', 0x696000, 0x1000, 768)]):
            struct.pack_into('<8sIIII', image, 328 + i*40, name, size, rva, 128, pos)
        struct.pack_into('<IIIIII', image, 640, 0x2e6f10, 0x2e6ffb, 0x696540,
                         0x2e7000, 0x2e7543, 0x696550)
        raw = bytes(image)
        self.assertTrue(audit.MAIL.search(raw.replace(b'\0', b'')))
        self.assertFalse(audit.inspect_bytes(raw, (), True))
        for enc in ('utf8', 'utf-16-le'):
            address = ('person' + '@private.invalid').encode(enc)
            self.assertTrue(audit.inspect_bytes(raw + b' ' + address, (), True))
            self.assertTrue(audit.inspect_bytes(raw[:640] + address + raw[664:], (), True))
        for index in (60, 64, 68, 88, 224, 368, 640):
            broken = bytearray(raw)
            broken[index] ^= 0x80
            if index == 640:
                broken[642] = 0xff
            self.assertEqual(audit.separate_runtime_addresses(bytes(broken)), bytes(broken))

    def test_no_mock_drive_exemptions(self):
        for path in [b'raw/sample.txt', b'sample.csv']:
            self.assertTrue(audit.audit_file('tests/demo.py', b'X:' + b'/' + path, {}, ()))
        self.assertFalse(audit.audit_file('tests/demo.py', b'synthetic/raw/sample.txt', {}, ()))

    def test_uploads(self):
        for name in ['private.ndax', 'data.csv', 'x.xlsx', 'tmp.opju', '.env.local',
                     'design/new.png', 'tests/data.zip', 'copy.exe', 'other.bin']:
            self.assertTrue(audit.audit_file(name, b'Synthetic', {}, ()))
        for raw in [b'12,15\n' * 8, b'PK\x03\x04', b'a\0b']:
            self.assertTrue(audit.audit_file('data.md', raw, {}, ()))

    def test_review(self):
        name = 'samples/demo.txt'
        data = b'Synthetic\n1,2'
        approved = {name: hashlib.sha256(data).hexdigest()}
        self.assertFalse(audit.audit_file(name, data, approved, ()))
        self.assertTrue(audit.audit_file(name, data + b'1', approved, ()))

    def test_distribution(self):
        files = {'dist/' + n: b'MZ' + n.encode() for n in audit.PAIR}
        manifest = {n: hashlib.sha256(files['dist/' + n]).hexdigest() for n in audit.PAIR}
        files['validation/distribution.json'] = json.dumps(manifest)
        audit.verify_distribution(files)
        for name in audit.PAIR:
            with self.assertRaises(ValueError):
                audit.verify_distribution({**files, 'dist/' + name: b'MZmodified'})
        for name in audit.LEGACY_BIN:
            self.assertTrue(audit.audit_file(name, b'MZ', {}, ()))

    def test_upstream_credits_are_exact_and_scoped(self):
        name = "THIRD_PARTY_NOTICES.md"
        lines = (audit.ROOT / name).read_bytes().splitlines()
        credits = [line for line in lines if audit.MAIL.search(line)]
        self.assertEqual({hashlib.sha256(line).hexdigest() for line in credits},
                         audit.UPSTREAM_CREDITS)
        for line in credits:
            self.assertFalse(audit.audit_file(name, line, {}, ()))
            self.assertTrue(audit.audit_file(name, line + b" changed", {}, ()))
            self.assertTrue(audit.audit_file("README.md", line, {}, ()))

    def test_zip(self):
        files = {'dist/' + n: n.encode() for n in audit.PAIR}
        with self.assertRaises(KeyError):
            audit.package(files)
        files.update({n: n.encode() for n in audit.LEGAL})
        self.assertTrue(audit.audit_file('THIRD_PARTY_NOTICES.md', b'new' + b'@private.invalid', {}, ()))
        files['private.csv'] = b'not for release'
        payload = audit.package(files)
        self.assertEqual(payload, audit.package(files))
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            self.assertEqual(z.namelist(), ['EchemSpan/' + n for n in audit.PAIR + audit.LEGAL])
            self.assertIsNone(z.testzip())
            for n in audit.PAIR + audit.LEGAL:
                self.assertEqual(z.read('EchemSpan/' + n), files['dist/' + n if n in audit.PAIR else n])
