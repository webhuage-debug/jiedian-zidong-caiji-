import json
import re
from contextlib import suppress
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .identity import node_fingerprint, uri_metadata
from .parsing import extract_node_links, path_priority, should_download, should_parse_file_content


DEFAULT_SOURCES = ("free-nodes/v2rayfree", "free-nodes/clashfree")
GITHUB_HOSTS = {"api.github.com", "raw.githubusercontent.com"}
REPO_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
SHA_PATTERN = re.compile(r"[a-f0-9]{40}")
DATE_PATTERN = re.compile(r"(?:19|20)\d{6}")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILES = 4


def normalize_repository(value):
    value = value.strip().rstrip("/")
    if "://" in value:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc.lower() != "github.com" or url.query or url.fragment:
            raise ValueError("请输入公开 GitHub 仓库地址或 owner/repo。")
        value = url.path.lstrip("/")
    if not REPO_PATTERN.fullmatch(value) or value.split("/")[1] in (".", ".."):
        raise ValueError("请输入公开 GitHub 仓库地址或 owner/repo。")
    return value


class GitHubOnlyRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in GITHUB_HOSTS:
            raise ValueError("已跳过 GitHub 以外的重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHubSource:
    def __init__(self):
        self.opener = build_opener(GitHubOnlyRedirect())

    def _get(self, url, limit):
        req = Request(url, headers={"User-Agent": "NodeRoute-Desktop", "Accept": "*/*"})
        with self.opener.open(req, timeout=8) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("响应超过大小限制")
        return data

    def _api(self, path):
        return json.loads(self._get(f"https://api.github.com/{path}", 8 * 1024 * 1024))

    def files(self, repo):
        repo = normalize_repository(repo)
        metadata = self._api(f"repos/{repo}")
        if metadata.get("private"):
            raise ValueError("此仓库未公开")
        branch = quote(metadata["default_branch"], safe="")
        commit_info = self._api(f"repos/{repo}/commits/{branch}")
        commit = commit_info["sha"]
        tree_sha = commit_info["commit"]["tree"]["sha"]
        if not SHA_PATTERN.fullmatch(commit) or not SHA_PATTERN.fullmatch(tree_sha):
            raise ValueError("GitHub 返回了无法识别的版本信息")
        tree = self._api(f"repos/{repo}/git/trees/{tree_sha}?recursive=1")
        candidates = (
            item["path"] for item in tree["tree"]
            if item.get("type") == "blob"
            and item.get("mode") == "100644"
            and should_download(item["path"], item.get("size"), MAX_FILE_BYTES)
        )
        def newest_first(path):
            tier, score, normalized = path_priority(path)
            date = DATE_PATTERN.search(normalized)
            return tier, score, -int(date.group()) if date else 0, normalized

        return commit, sorted(candidates, key=newest_first)[:MAX_FILES]

    def text(self, repo, commit, path):
        url = f"https://raw.githubusercontent.com/{repo}/{commit}/{quote(path, safe='/')}"
        return self._get(url, MAX_FILE_BYTES).decode("utf-8-sig", errors="replace")


def parse_nodes(text, path):
    if not should_parse_file_content(path, text):
        return ()
    nodes = []
    for uri in extract_node_links(text):
        if len(uri) > 8192:
            continue
        with suppress(ValueError):
            info = uri_metadata(uri)
            if info["server"] and 1 <= (port := int(info["port"])) <= 65535:
                nodes.append((node_fingerprint(uri), uri, info["protocol"], info["server"], port))
    return nodes


def reason(exc):
    if isinstance(exc, HTTPError):
        if exc.code in (403, 429):
            return f"GitHub 暂时限制请求（HTTP {exc.code}）"
        if exc.code == 404:
            return "找不到此公开仓库或文件"
        return f"GitHub 返回 HTTP {exc.code}"
    if isinstance(exc, (URLError, TimeoutError)):
        return "访问 GitHub 超时或网络不可达"
    return "响应无法读取、过大或格式无效"


class Collection:
    NETWORK_ERRORS = (OSError, ValueError, KeyError, TypeError)
    FILE_ERRORS = (*NETWORK_ERRORS, RecursionError)

    def __init__(self, store, repositories, client=None):
        self.store = store
        self.repositories = repositories
        self.client = client if client is not None else GitHubSource()
        self.cancelled = Event()

    def cancel(self):
        self.cancelled.set()

    def run(self, on_progress, on_log):
        inserted = duplicates = failures = 0
        try:
            for index, repo in enumerate(self.repositories, 1):
                if self.cancelled.is_set():
                    break
                on_progress(index - 1, "正在采集", f"{index} / {len(self.repositories)} · {repo}")
                try:
                    commit, paths = self.client.files(repo)
                except self.NETWORK_ERRORS as exc:
                    failures += 1
                    on_log(f"警告 · {repo}：{reason(exc)}。")
                    continue

                processed_files = 0
                for path in paths:
                    if self.cancelled.is_set():
                        break
                    try:
                        text = self.client.text(repo, commit, path)
                        rows = parse_nodes(text, path)
                    except self.FILE_ERRORS as exc:
                        on_log(f"警告 · 跳过 {repo} 的一个文件：{reason(exc)}。")
                        continue
                    if self.cancelled.is_set():
                        break
                    found = self.store.add_nodes(repo, rows)
                    processed_files += 1
                    inserted += found
                    duplicates += len(rows) - found
                if paths and not processed_files and not self.cancelled.is_set():
                    failures += 1
                on_log(f"{repo} · 已读取 {processed_files} / {len(paths)} 个候选文件。")
                on_progress(index, "正在采集", f"已处理 {index} / {len(self.repositories)} 个来源。")
        except Exception:
            on_log("错误 · 无法处理本轮数据或写入本地数据库。")
            state = "失败"
        else:
            if self.cancelled.is_set():
                state = "已停止"
            elif failures == len(self.repositories):
                state = "失败"
            else:
                state = "已完成"
        return state, inserted, duplicates, failures
