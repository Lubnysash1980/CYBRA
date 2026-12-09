"""Golden evidence tests: independent archive hash, isolated restore, tamper rejection."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_archive(archive_path, expected_hash, destination):
    if sha256(archive_path) != expected_hash:
        raise ValueError("Archive SHA-256 mismatch")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as tar:
        members = tar.getmembers()
        if not members:
            raise ValueError("Empty archive")
        for member in members:
            parts = Path(member.name)
            if (parts.is_absolute() or ".." in parts.parts
                    or not parts.parts or parts.parts[0] != "sandbox"
                    or not (member.isfile() or member.isdir())):
                raise ValueError("Unsafe archive member")
        tar.extractall(destination, members=members, filter="data")
    return destination


class GoldenEvidenceTests(unittest.TestCase):
    def test_hash_and_independent_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source" / "sandbox"
            source.mkdir(parents=True)
            original = source / "ledger.json"
            original.write_bytes(b'{"ledger":"CYBRA","seq":1}')
            archive = root / "dump.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(original, arcname="sandbox/ledger.json")
            archive_hash = sha256(archive)
            restore = verify_archive(archive, archive_hash, root / "independent")
            self.assertEqual(sha256(original), sha256(restore / "sandbox" / "ledger.json"))
            self.assertEqual(archive_hash, sha256(archive))

    def test_modified_archive_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "dump.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                payload = b"original"
                info = tarfile.TarInfo("sandbox/ledger.txt")
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            expected = sha256(archive)
            with archive.open("ab") as f:
                f.write(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                verify_archive(archive, expected, root / "restore")

    def test_unsafe_member_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "unsafe.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                payload = b"unsafe"
                info = tarfile.TarInfo("../outside.txt")
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                verify_archive(archive, sha256(archive), root / "restore")


if __name__ == "__main__":
    unittest.main()
