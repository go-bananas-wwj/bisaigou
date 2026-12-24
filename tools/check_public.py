#!/usr/bin/env python3
"""Check the actual Git index or commit tree. Report locations, never values."""
import argparse, re, subprocess, sys
from pathlib import PurePosixPath

# Explicit boundaries also apply when a file was staged with git add -f.
ALLOWED = re.compile(
    r"(?:[a-z_]+\.py|README\.md|CONTRIBUTING\.md|SECURITY\.md|NOTICE|LICENSE|Makefile|pyproject\.toml|requirements\.txt|\.gitignore|\.env\.example|"
    r"\.githooks/pre-(?:push|commit)|tools/check_public\.py|tests/test_[a-z_0-9]+\.py|"
    r"deploy/(?:README\.md|configure-wechat|bisaigou\.(?:timer|service)|[a-z-]+requirements\.txt)|"
    r"longform/(?:[a-z_]+\.(?:py|css)|templates/[a-z-]+\.(?:html|css))|"
    r"web/(?:__init__\.py|README\.md|ICONS-LICENSE\.txt|build\.py|catalogue\.(?:js|css)|funds\.(?:html|js)|layout\.html|lucide\.svg)|"
    r"worker/(?:README\.md|worker\.mjs|build\.mjs))"
)
RULES = {
    "GitHub credential": r"\b(?:gh[pousr]_[a-zA-Z0-9]{20,}|github_pat_[A-Za-z0-9_]{32,})",
    "provider credential": r"\b(?:ms-[a-fA-F0-9-]{32,}|sk-[A-Za-z0-9_-]{20,}|wx[0-9a-fA-F]{16})\b",
    "private key": r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----",
    "embedded basic auth": r"https?://[^/\s:@]+:[^/\s@]+@",
    "access token in URL": r"(?i)[?&](?:access_token|token|appsecret|secret)=[a-z0-9_.-]{12,}",
    "credential assignment": r"(?im)^\s*(?:export\s+)?(?:[A-Z0-9_]*(?:TOKEN|PASSWORD|APPSECRET|API_KEY|PRIVATE_KEY|CATALOG_KEY)|WECHAT_APPID)[ \t]*=[ \t]*['\"]?[A-Za-z\d+_./=-]{8,}",
    "private user path": r"/(?:Users|home)/[\w.-]+/",
    "private IPv4": r"(?<![\w.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\w.])",
    "live deployment": r"https?://[\w-]+\.(?:ms\.show|[a-z0-9.-]*chatgpt\.site)\b",
    "daily article or dump": r'(?i)"(?:wx_body_assets|brief_inputs|thumb_media_id|access_token|openid)"\s*:\s*"[\w.-]{14,}"',
}


def git(*args):
    return subprocess.check_output(["git", *args])


def scan(name, content):
    if not ALLOWED.fullmatch(name) or ".." in PurePosixPath(name).parts:
        return ["outside public source tree"]
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return ["binary content"]
    if "\x00" in text:
        return ["binary content"]
    errors = []
    for label, pattern in RULES.items():
        for m in re.finditer(pattern, text):
            errors.append(f"{label} line {1+text[:m.start()].count(chr(10))}")
    return errors


def check(tree=None):
    raw = git("ls-tree", "-r", "-z", tree) if tree else git("ls-files", "--stage", "-z")
    files = 0
    failed = False
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        path = path.decode("utf-8")
        info = meta.decode().split()
        oid = info[2] if tree else info[1]
        if info[0] not in ("100644", "100755"):
            errors = ["link or submodule"]
        elif not tree and info[2] != "0":
            errors = ["unresolved merge"]
        else:
            errors = scan(path, git("cat-file", "blob", oid))
        files += 1
        for error in errors:
            failed = True
            print(f"BLOCK {path}: {error}", file=sys.stderr)
    if failed or not files:
        raise SystemExit("Public source check failed or empty index")
    print(f"Public source check passed: {files} files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", action="store_true")
    if parser.parse_args().history:
        for commit in git("rev-list", "--all").decode().splitlines():
            check(commit)
    else:
        check()
