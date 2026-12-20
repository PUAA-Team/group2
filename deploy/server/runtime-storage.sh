#!/usr/bin/env bash
# Resolve the bind mount from the same Compose project used by backup and restore.
resolve_app_runtime() {
  local root="$1" mount
  mount="$(compose config --format json | "${MODEL_PLATFORM_PYTHON:-python3}" -c '
import json
import sys

api = json.load(sys.stdin)["services"]["api"]
mounts = [volume for volume in api.get("volumes", []) if volume["target"] == "/runtime"]
if mounts:
    if len(mounts) != 1 or mounts[0]["type"] != "bind" or not mounts[0].get("source"):
        sys.exit("api 的 /runtime 必须是唯一的宿主机绑定目录")
    print(mounts[0]["source"])
')" || { echo "无法解析 Compose 的 api /runtime 挂载，已中止" >&2; return 1; }

  if [ -n "$mount" ]; then
    if [[ "$mount" =~ ^[A-Za-z]: ]] && command -v cygpath >/dev/null; then
      cygpath -u "$mount"
    else
      printf '%s\n' "$mount"
    fi
  elif [ ! -d "$root/runtime/app" ] && [ -d "$root/runtime/storage" ]; then
    printf '%s\n' "$root/runtime"
  else
    printf '%s\n' "$root/runtime/app"
  fi
}
