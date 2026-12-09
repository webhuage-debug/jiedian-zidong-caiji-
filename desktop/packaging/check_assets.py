import hashlib
import json
import struct
import sys
import tarfile
from pathlib import Path
from zipfile import ZipFile


directory = Path(sys.argv[1])
version = sys.argv[2]
targets = {
    "windows-x64": ("zip", "/NodeRoute.exe", 0x8664),
    "macos-arm64": ("tar.gz", "/Contents/MacOS/NodeRoute", 0x0100000C),
    "macos-x64": ("tar.gz", "/Contents/MacOS/NodeRoute", 0x01000007),
    "linux-x64": ("tar.gz", "/NodeRoute", 62),
}


def check_binary(target, header, number):
    if target.startswith("windows"):
        assert header[:2] == b"MZ", target
        index = struct.unpack_from("<I", header, 0x3C)[0]
        assert header[index:index + 4] == b"PE\0\0", target
        assert struct.unpack_from("<H", header, index + 4)[0] == number, target
    elif target.startswith("macos"):
        if header[:4] == b"\xcf\xfa\xed\xfe":
            assert struct.unpack_from("<I", header, 4)[0] == number, target
        else:
            assert header[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"), target
            entry_size = 20 if header[:4] == b"\xca\xfe\xba\xbe" else 32
            count = struct.unpack_from(">I", header, 4)[0]
            arches = [struct.unpack_from(">I", header, 8 + i * entry_size)[0] for i in range(count)]
            assert number in arches, target
    else:
        assert header[:6] == b"\x7fELF\x02\x01", target
        assert struct.unpack_from("<H", header, 18)[0] == number, target


manifest = []
for target, (extension, executable, machine) in targets.items():
    filename = f"NodeRoute-{version}-{target}.{extension}"
    path, = directory.rglob(filename)
    if extension == "zip":
        with ZipFile(path) as archive:
            assert archive.testzip() is None, filename
            member, = (name for name in archive.namelist() if name.endswith(executable))
            with archive.open(member) as binary:
                check_binary(target, binary.read(4096), machine)
            assert any(name.endswith("/THIRD-PARTY-NOTICES.md") for name in archive.namelist())
    else:
        with tarfile.open(path, "r:gz") as archive:
            member, = (item for item in archive.getmembers()
                       if item.isfile() and item.name.endswith(executable))
            assert member.mode & 0o111, filename
            with archive.extractfile(member) as binary:
                check_binary(target, binary.read(4096), machine)
            assert any(name.endswith("/THIRD-PARTY-NOTICES.md") for name in archive.getnames())
    with path.open("rb") as asset:
        digest = hashlib.file_digest(asset, "sha256").hexdigest()
    manifest.append({"name": filename, "size": path.stat().st_size, "digest": "sha256:" + digest})

print(json.dumps(manifest, indent=2))
