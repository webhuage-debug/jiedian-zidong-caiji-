import json
import re
from urllib.request import Request, urlopen


REPOSITORY = "webhuage-debug/jiedian-zidong-caiji-"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
VERSION = re.compile(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})")


def version_tuple(value):
    matches = VERSION.fullmatch(value)
    return tuple(map(int, matches.groups())) if matches else ()


def latest_release():
    request = Request(RELEASE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "NodeRoute-Desktop"})
    with urlopen(request, timeout=8) as response:
        payload = json.loads(response.read(262_144))
    tag = payload.get("tag_name", "")
    if payload.get("draft") or payload.get("prerelease") or not version_tuple(tag):
        raise ValueError("无法识别正式版版本号。")
    return tag
