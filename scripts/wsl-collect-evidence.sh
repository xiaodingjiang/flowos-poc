#!/bin/bash
# 采集 AgentTeams 真实运行证据：房间时间线 + 资源状态 → /workspace/evidence-agentteams/
set -uo pipefail
OUT="/workspace/evidence-agentteams"
mkdir -p "$OUT"

BASE="http://127.0.0.1:6167"
TOKEN=$(curl -s -m 10 -X POST "$BASE/_matrix/client/v3/login" -H "Content-Type: application/json" \
  -d '{"type":"m.login.password","identifier":{"type":"m.id.user","user":"admin"},"password":"${MATRIX_ADMIN_PASSWORD:-changeme}"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin).get(\"access_token\",\"\"))")

# 1. 团队房间全量消息时间线
python3 - "$TOKEN" "$OUT" <<'EOF'
import json, sys, urllib.request, urllib.parse
token, out = sys.argv[1], sys.argv[2]
BASE = "http://127.0.0.1:6167"
room = "!zmxFLqLVpP8rjjKFJ0:matrix-local.agentteams.io:18080"
rid = urllib.parse.quote(room, safe="")
req = urllib.request.Request(f"{BASE}/_matrix/client/v3/rooms/{rid}/messages?dir=b&limit=200",
                             headers={"Authorization": f"Bearer {token}"})
with urllib.request.urlopen(req, timeout=20) as resp:
    data = json.loads(resp.read().decode())
msgs = []
for ev in data.get("chunk", []):
    if ev["type"] == "m.room.message":
        msgs.append({
            "ts": ev.get("origin_server_ts"),
            "sender": ev["sender"],
            "body": ev["content"].get("body", ""),
        })
msgs.reverse()
with open(f"{out}/team-room-timeline.jsonl", "w", encoding="utf-8") as f:
    for m in msgs:
        f.write(json.dumps(m, ensure_ascii=False) + "\n")
print(f"team room messages: {len(msgs)}")
EOF

# 2. 资源状态
docker exec agentteams-manager agt get workers -o json > "$OUT/workers.json" 2>&1
docker exec agentteams-manager agt get teams -o json > "$OUT/teams.json" 2>&1
docker exec agentteams-manager agt get humans -o json > "$OUT/humans.json" 2>&1
docker exec agentteams-manager agt get managers -o json > "$OUT/managers.json" 2>&1

echo "=== 资源摘要 ==="
python3 - <<'EOF'
import json
for f in ["workers", "teams", "humans", "managers"]:
    d = json.load(open(f"/workspace/evidence-agentteams/{f}.json"))
    items = d.get(f, [])
    print(f"{f}: {len(items)}")
    for it in items:
        name = it.get("name")
        phase = it.get("phase") or it.get("state")
        extra = ""
        if f == "workers":
            extra = f"runtime={it.get('runtime')} model={it.get('model')} room={it.get('roomID','')[:20]}"
        elif f == "teams":
            extra = f"leaderReady={it.get('leaderReady')} readyWorkers={it.get('readyWorkers')}/{it.get('totalWorkers')}"
        elif f == "humans":
            extra = f"permissionLevel={it.get('permissionLevel')}"
        print(f"  - {name}: {phase} {extra}")
EOF
echo "证据已采集到: $OUT"
