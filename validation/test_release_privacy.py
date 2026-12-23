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
