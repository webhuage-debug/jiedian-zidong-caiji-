import hashlib
import shutil
from urllib.request import urlopen
from zipfile import ZipFile


VERSION = "v26.11.9"
ASSETS = {
    "windows-x64": ("Xray-windows-64.zip", "1262522266337b824f07beb8e1375786b437683b3890105469088f8e17e0a69d"),
    "macos-arm64": ("Xray-macos-arm64-v8a.zip", "233f0c66681cd0726f81a6b2b6ed6a5710869e312047b522e46ed53035bebd26"),
    "macos-x64": ("Xray-macos-64.zip", "488963e676e06f5e48547f9dd38116aaca8de4234959b4272ae8f284e658dfd0"),
    "linux-x64": ("Xray-linux-64.zip", "b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82"),
}


def install_core(target, archive_path, executable_dir, licenses_dir):
    asset, expected = ASSETS[target]
    if not archive_path.is_file():
        url = f"https://github.com/XTLS/Xray-core/releases/download/{VERSION}/{asset}"
        with urlopen(url, timeout=60) as response, archive_path.open("wb") as file:
            shutil.copyfileobj(response, file)
    with archive_path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != expected:
            raise RuntimeError(f"SHA256 mismatch for official Xray asset {asset}")
    core_dir = executable_dir / "node-route-core"
    core_dir.mkdir()
    name = "xray.exe" if target.startswith("windows") else "xray"
    core = core_dir / name
    with ZipFile(archive_path) as archive:
        for member, destination in ((name, core), ("LICENSE", licenses_dir / "Xray-MPL-2.0.txt")):
            with archive.open(member) as source, destination.open("wb") as file:
                shutil.copyfileobj(source, file)
    core.chmod(0o755)
    return core
