"""Confirm a staging release's authenticated synthetic sentinel; no report secrets."""
from http.cookiejar import CookieJar
import json
import sys
from urllib.request import (build_opener, HTTPCookieProcessor, ProxyHandler, Request)


def main():
    port, action = sys.argv[1:3]
    if not port.isdigit() or not 1024 <= int(port) <= 65535 or action not in ("write", "read"):
        raise ValueError("expected one local port and write/read")
    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        raise ValueError("missing synthetic password on stdin")
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path, payload=None, csrf=None):
        content = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"}
        if csrf:
            headers["X-CSRF-Token"] = csrf
        with http.open(Request(f"http://127.0.0.1:{port}/api/v1{path}", data=content, headers=headers), timeout=5) as result:
            return json.load(result)["data"]

    session = request("/auth/login", {"account": "release-drill", "password": password})
    name = "隔离发布演练哨兵"
    if action == "write":
        request("/workspaces", {"name": name}, session["csrf_token"])
    spaces = request("/workspaces")
    if not any(space["name"] == name for space in spaces):
        raise RuntimeError("隔离哨兵数据未保留")
    print("Authenticated synthetic workspace sentinel: verified.")


if __name__ == "__main__":
    main()
