import hashlib
from urllib.request import Request, urlopen


FONT_SOURCE = (
    "https://raw.githubusercontent.com/google/fonts/"
    "a85815a42757630ce188fdad368c2dfc444d4773/ofl/notosanssc"
)
FONT_FILES = (
    ("NotoSansSC%5Bwght%5D.ttf", "NotoSansSC.ttf", 17_772_300,
     "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"),
    ("OFL.txt", "NotoSansSC-OFL.txt", 4_388,
     "1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9"),
)


def install_font_assets(program_dir, licenses_dir, local_assets=None):
    program_dir.mkdir(exist_ok=True)
    for (upstream, name, size, expected), directory in zip(FONT_FILES, (program_dir, licenses_dir)):
        if local_assets is None:
            request = Request(f"{FONT_SOURCE}/{upstream}", headers={"User-Agent": "NodeRoute-Desktop-Build"})
            with urlopen(request, timeout=45) as response:
                data = response.read(size + 1)
        else:
            data = (local_assets / name).read_bytes()
        if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"Font asset size or SHA-256 mismatch: {name}")
        (directory / name).write_bytes(data)
