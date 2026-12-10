import argparse
import os
import platform
import runpy
import shutil
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

from font_assets import install_font_assets
from xray import install_core

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
VERSION = runpy.run_path(str(DESKTOP / "node_route" / "__init__.py"))["__version__"]
LICENCES = DESKTOP / "packaging" / "licenses"
PYTHON_LICENSE = Path(sys.base_prefix) / "LICENSE.txt"
if not PYTHON_LICENSE.is_file():
    PYTHON_LICENSE = Path(sys.base_prefix) / "lib" / "python3.12" / "LICENSE.txt"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=("windows-x64", "macos-arm64", "macos-x64", "linux-x64"))
    parser.add_argument("--xray-archive", type=Path)
    parser.add_argument("--font-assets", type=Path)
    args = parser.parse_args()
    target = args.target
    os_name = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}[platform.system()]
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}[machine]
    if target != f"{os_name}-{arch}":
        raise RuntimeError(f"Build host {os_name}-{arch} does not match {target}")

    out = ROOT / "desktop-dist"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".node-route-build-", dir=ROOT) as directory:
        build = Path(directory)
        dist = build / "dist"
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed", "--noupx",
                "--name", "NodeRoute", "--distpath", str(dist), "--workpath", str(build / "tmp"),
                "--specpath", str(build), str(DESKTOP / "main.py"),
            ],
            cwd=ROOT,
            check=True,
        )
        if os_name == "macos":
            content = dist / "NodeRoute.app"
            executable = content / "Contents" / "MacOS" / "NodeRoute"
            archive_root = build / "package"
            archive_root.mkdir()
            shutil.move(str(content), archive_root)
            executable = archive_root / "NodeRoute.app" / executable.relative_to(content)
        else:
            archive_root = dist / "NodeRoute"
            executable = archive_root / ("NodeRoute.exe" if os_name == "windows" else "NodeRoute")

        package_licenses = archive_root / "licenses"
        shutil.copytree(LICENCES, package_licenses)
        install_font_assets(executable.parent / "node-route-font", package_licenses, args.font_assets)
        core = install_core(target, args.xray_archive or build / "xray.zip", executable.parent, package_licenses)
        subprocess.run([str(core), "version"], check=True, timeout=15, capture_output=True)
        subprocess.run(
            [str(executable), "--smoke-test", "--data-dir", str(build / "test-data")],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            check=True,
            timeout=30,
        )
        shutil.copy2(DESKTOP / "README.md", archive_root)
        shutil.copy2(DESKTOP / "packaging" / "THIRD-PARTY-NOTICES.md", archive_root)
        if PYTHON_LICENSE.is_file():
            shutil.copy2(PYTHON_LICENSE, package_licenses / "Python-LICENSE.txt")
        else:
            shutil.copy2(LICENCES / "Python-PSF-LICENSE.txt", package_licenses / "Python-LICENSE.txt")
        pyinstaller = distribution("PyInstaller")
        copying = next(path for path in pyinstaller.files if str(path).endswith("/licenses/COPYING.txt"))
        shutil.copy2(pyinstaller.locate_file(copying), package_licenses / "PyInstaller-COPYING.txt")
        archive_format = "zip" if os_name == "windows" else "gztar"
        result = shutil.make_archive(
            str(out / f"NodeRoute-{VERSION}-{target}"), archive_format,
            root_dir=archive_root.parent, base_dir=archive_root.name,
        )
        print(result)


if __name__ == "__main__":
    main()
