#!/usr/bin/env bash
# Synthetic HTTPS ingress only; never WOKKER, database access, or a permanent service.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
readonly IMAGE='python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d'
readonly NAME='wokker-https-preflight'
die() { printf 'HOLD: %s\n' "$*" >&2; exit 1; }
[[ $# -ge 2 && $1 == --test-only ]] || die 'explicit --test-only required'
case "$2" in
    --public-ingress)
        shift 2
        [[ $# -ge 4 && $1 == --ip ]] || die 'usage: --test-only --public-ingress --ip PUBLIC-IP --allow CLIENT-IP [--allow CLIENT-IP]'
        public=1
        server_ip=$2
        shift 2
        allowed=()
        while (( $# )); do
            [[ $# -ge 2 && $1 == --allow ]] || die 'exact client IPv4 allowlist required'
            allowed+=("$2")
            shift 2
        done
        [[ ${#allowed[@]} -ge 1 && ${#allowed[@]} -le 3 ]] || die 'one to three exact client IPv4 addresses required'
        ttl=240
        ;;
    --local-fixture)
        [[ $# == 2 ]] || die 'local fixture accepts no host address or port'
        public=0
        ttl=40
        ;;
    *) die 'choose --public-ingress or isolated --local-fixture' ;;
esac
[[ $(id -u) == 0 ]] || die 'local rootful Docker operator required'
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] || die 'locked linux amd64 image only'
for c in docker ip ss python3 openssl sha256sum flock awk sort; do
    command -v "$c" >/dev/null || die "missing prerequisite: $c"
done
[[ -S /var/run/docker.sock ]] || die 'local Docker socket missing'
[[ -z ${DOCKER_HOST:-} && -z ${DOCKER_CONTEXT:-} ]] || die 'ambient Docker endpoint refused'
if (( public )); then
    assigned=$(ip -j -4 addr show)
    python3 - "$server_ip" "$assigned" "${allowed[@]}" <<'PY'
import ipaddress,json,sys
def qualify(x):
    a=ipaddress.IPv4Address(x)
    if str(a)!=x or not a.is_global or a.is_multicast or a.is_reserved or a.is_unspecified:
        raise ValueError("global exact IPv4 required")
    return a
try:
    host=qualify(sys.argv[1])
    clients=[qualify(x) for x in sys.argv[3:]]
    if host in clients or len(set(clients))!=len(clients):
        raise ValueError("duplicate or server address")
    if not any(i.get("ifname")!="lo" and any(a.get("local")==str(host) and a.get("scope")=="global"
            for a in i.get("addr_info",[])) for i in json.loads(sys.argv[2])):
        raise ValueError("not a local public interface")
except (ValueError,TypeError):
    print("HOLD: exact assigned public IPv4 and distinct global client IPv4 addresses required",file=sys.stderr)
    sys.exit(1)
PY
fi
exec 9>/run/lock/wokker-https-preflight.lock
flock -n 9 || die 'another HTTPS fixture invocation is active'
work=$(mktemp -d /run/wokker-https-preflight.XXXXXXXX)
readonly work
mkdir -m 700 "$work/docker-config"
nonce=$(openssl rand -hex 16)
[[ $nonce =~ ^[0-9a-f]{32}$ ]] || die 'challenge generation failed'
dock() {
    env -i PATH="$PATH" HOME="$work" docker --config "$work/docker-config" --host unix:///var/run/docker.sock "$@"
}
armed=0
cleanup() {
    rc=$?
    trap - EXIT INT TERM
    set +e
    bad=0
    if (( armed )); then
        ids=$(dock ps -aq --filter "label=wokker.https-preflight=$nonce") || bad=1
        if [[ -n $ids ]]; then
            while read -r id; do
                if [[ $id =~ ^[0-9a-f]{12,64}$ ]] && [[ $(dock inspect "$id" --format '{{index .Config.Labels "wokker.https-preflight"}}') == "$nonce" ]]; then
                    dock rm -f "$id" >/dev/null || bad=1
                else
                    bad=1
                fi
            done <<< "$ids"
        fi
        networks=$(dock network ls --format '{{.Name}}') || bad=1
        if grep -Fxq "$NAME" <<< "$networks"; then
            if [[ $(dock network inspect "$NAME" --format '{{index .Labels "wokker.https-preflight"}}') == "$nonce" ]]; then
                dock network rm "$NAME" >/dev/null || bad=1
            else
                bad=1
            fi
        fi
    fi
    if (( bad )); then
        printf 'HOLD: owned fixture cleanup incomplete; workspace retained: %s\n' "$work" >&2
        exit 1
    fi
    rm -rf -- "$work"
    if (( rc==0 )); then
        printf 'HTTPS_PREFLIGHT_CLEANED: exact temporary fixture removed\n'
    else
        printf 'HTTPS_PREFLIGHT_HOLD: no successful ingress claim, owned fixture removed\n' >&2
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ver=$(dock version --format '{{.Server.Version}}')
[[ $(printf '%s\n' 26.0.0 "$ver" | sort -V | head -n1) == 26.0.0 ]] || die 'Docker server 26+ required'
[[ $(dock info --format '{{.OSType}} {{.Architecture}}') == 'linux x86_64' ]] || die 'local linux amd64 Docker required'
# Guard all names and any host TCP/UDP 443 listeners; no existing process is stopped.
dock ps -a --format '{{.Names}}' > "$work/container-names"
dock network ls --format '{{.Name}}' > "$work/network-names"
! grep -Eq "^$NAME($|-|_)" "$work/container-names" || die 'existing HTTPS fixture container'
! grep -Fxq "$NAME" "$work/network-names" || die 'existing HTTPS fixture network'
port_guard() {
    tcp=$(ss -H -ltn 'sport = :443')
    udp=$(ss -H -lun 'sport = :443')
    [[ -z $tcp && -z $udp ]] || die 'existing host 443 listener'
    dock ps --format '{{.Ports}}' > "$work/published-ports"
    ! grep -Eq '(^|[ :])443->' "$work/published-ports" || die 'existing Docker 443 binding'
}
port_guard
dock pull "$IMAGE" >/dev/null
# Own a unique bridge; only the local CI fixture is internal (no host ports).
armed=1
if (( public )); then
    dock network create --driver bridge --label "wokker.https-preflight=$nonce" "$NAME" >/dev/null
    publish=(--publish "$server_ip:443:8443/tcp")
    static_ip=()
    expected_host="$server_ip"
else
    dock network create --driver bridge --internal --label "wokker.https-preflight=$nonce" "$NAME" >/dev/null
    subnet=$(dock network inspect "$NAME" --format '{{(index .IPAM.Config 0).Subnet}}')
    mapfile -t fixture_ips < <(python3 - "$subnet" <<'PY'
import ipaddress,sys
n=ipaddress.IPv4Network(sys.argv[1])
assert n.is_private and n.num_addresses >= 32
for i in (20,21,22):
    print(n.network_address+i)
PY
)
    [[ ${#fixture_ips[@]} == 3 ]] || die 'isolated fixture IP allocation failed'
    server_ip=${fixture_ips[0]}
    allowed=("${fixture_ips[1]}")
    disallowed=${fixture_ips[2]}
    expected_host="$server_ip:8443"
    publish=()
    static_ip=(--ip "$server_ip")
fi
# Independent ephemeral TLS identity for this exact IP; no domain or real key.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$server_ip" \
    -addext "subjectAltName=IP:$server_ip" \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign' \
    -addext 'extendedKeyUsage=serverAuth' \
    -keyout "$work/server.key" -out "$work/server.crt" >/dev/null 2>&1
openssl verify -CAfile "$work/server.crt" -verify_ip "$server_ip" "$work/server.crt" >/dev/null
fingerprint=$(openssl x509 -in "$work/server.crt" -outform DER | sha256sum | cut -d' ' -f1)
chown 10001:10001 "$work/server.key"
chmod 0600 "$work/server.key"
chmod 0444 "$work/server.crt"
python3 - "$work/config.json" "$ttl" "$nonce" "$expected_host" "${allowed[@]}" <<'PY'
import json,sys
with open(sys.argv[1],"w") as f:
    json.dump({"ttl":int(sys.argv[2]),"nonce":sys.argv[3],"host":sys.argv[4],"allowed":sys.argv[5:]},f)
PY
cat > "$work/server.py" <<'PY'
# Deliberately minimal, no file serving, remote calls, credentials or application.
import http.server,json,os,signal,ssl,sys
from pathlib import Path
assert os.geteuid()==10001
c=json.loads(Path("/fixture/config.json").read_text())
assert 1<=c["ttl"]<=240 and len(c["nonce"])==32 and 1<=len(c["allowed"])<=3
allowed=frozenset(c["allowed"])
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version=ssl.TLSVersion.TLSv1_2
ctx.load_cert_chain("/fixture/server.crt","/fixture/server.key")
class Server(http.server.HTTPServer):
    request_queue_size=8
    def get_request(self):
        raw,peer=super().get_request()
        # Raw transport peer before TLS; never trust Forwarded/XFF or headers.
        if peer[0] not in allowed:
            raw.close()
            raise OSError("source refused")
        raw.settimeout(2)
        try:
            return ctx.wrap_socket(raw,server_side=True),peer
        except (OSError,ssl.SSLError):
            raw.close()
            raise OSError("TLS refused") from None
class Handler(http.server.BaseHTTPRequestHandler):
    server_version="synthetic"
    sys_version=""
    protocol_version="HTTP/1.0"
    def log_message(self,*args):
        pass
    def reply(self,status,body=b""):
        self.close_connection=True
        self.send_response(status)
        self.send_header("Content-Type","text/plain")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Connection","close")
        self.end_headers()
        if body:
            self.wfile.write(body)
    def send_error(self,code,*args,**kwargs):
        self.reply(code)
    def do_GET(self):
        host=self.headers.get("Host","")
        if self.path!="/health/"+c["nonce"] or host not in (c["host"],c["host"]+":443"):
            self.reply(404)
            return
        self.reply(200,("SYNTHETIC_HTTPS_OK "+c["nonce"]+"\n").encode("ascii"))
        print("ALLOWED_CHALLENGE_OK",flush=True)
def stop(*args):
    raise SystemExit(0)
signal.signal(signal.SIGALRM,stop)
signal.signal(signal.SIGTERM,stop)
with Server(("0.0.0.0",8443),Handler) as server:
    signal.alarm(c["ttl"])
    print("SYNTHETIC_READY",flush=True)
    server.serve_forever(poll_interval=0.2)
PY
chmod 0444 "$work/config.json" "$work/server.py"
port_guard
cid=$(dock run -d --rm --name "$NAME" --label "wokker.https-preflight=$nonce" \
    --network "$NAME" "${static_ip[@]}" "${publish[@]}" \
    --user 10001:10001 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --pids-limit 32 --memory 64m --cpus 0.25 --restart no \
    --mount "type=bind,src=$work/server.py,dst=/fixture/server.py,readonly" \
    --mount "type=bind,src=$work/config.json,dst=/fixture/config.json,readonly" \
    --mount "type=bind,src=$work/server.crt,dst=/fixture/server.crt,readonly" \
    --mount "type=bind,src=$work/server.key,dst=/fixture/server.key,readonly" \
    "$IMAGE" python -B -u /fixture/server.py)
dock inspect "$cid" > "$work/container.json"
python3 - "$work/container.json" "$public" "$server_ip" "$NAME" <<'PY'
import json,sys
c=json.load(open(sys.argv[1]))[0]
h=c["HostConfig"]
assert c["Config"]["User"]=="10001:10001" and h["ReadonlyRootfs"] is True
assert not h["Privileged"] and h["CapDrop"]==["ALL"] and "no-new-privileges:true" in h["SecurityOpt"]
assert h["Memory"]==64*1024**2 and h["NanoCpus"]==250000000 and h["PidsLimit"]==32
assert h["RestartPolicy"]["Name"]=="no"
assert set(c["NetworkSettings"]["Networks"])=={sys.argv[4]}
if sys.argv[2]=="1":
    assert h["PortBindings"]=={"8443/tcp":[{"HostIp":sys.argv[3],"HostPort":"443"}]}
else:
    assert not h["PortBindings"]
assert len(c["Mounts"])==4 and all(not m["RW"] for m in c["Mounts"])
PY
for i in {1..20}; do
    logs=$(dock logs "$cid" 2>&1)
    if grep -Fxq SYNTHETIC_READY <<< "$logs"; then break; fi
    sleep 0.2
done
grep -Fxq SYNTHETIC_READY <<< "$logs" || die 'TLS fixture not ready'
printf 'HTTPS_TEST_IP=%s\nCERT_SHA256=%s\nCHALLENGE=%s\nTTL_SECONDS=%s\n' "$server_ip" "$fingerprint" "$nonce" "$ttl"
if (( public )); then
    printf 'PUBLIC_HTTPS_BOUND: exact assigned IPv4 TCP443, transport allowlist, temporary synthetic GET only\n'
    printf 'Await external verified TLS/hash/challenge proof; binding alone is NOT ingress proof.\n'
else
    [[ $(dock network inspect "$NAME" --format '{{.Internal}}') == true ]] || die 'fixture network not internal'
    # Test clients share no host network and are removed only by their unique labels.
    dock run --rm -i --name "$NAME-client-allowed" --label "wokker.https-preflight=$nonce" \
        --network "$NAME" --ip "${allowed[0]}" --user 10001:10001 --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --mount "type=bind,src=$work/server.crt,dst=/fixture/server.crt,readonly" \
        "$IMAGE" python -B - "$server_ip" "$fingerprint" "$nonce" <<'PY'
import hashlib,http.client,socket,ssl,sys
ip,fingerprint,nonce=sys.argv[1:]
ctx=ssl.create_default_context(cafile="/fixture/server.crt")
c=http.client.HTTPSConnection(ip,8443,context=ctx,timeout=3)
c.connect()
assert hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest()==fingerprint
c.request("GET","/health/"+nonce,headers={"X-Forwarded-For":"203.0.113.1"})
r=c.getresponse()
assert r.status==200 and r.read()==("SYNTHETIC_HTTPS_OK "+nonce+"\n").encode()
c.close()
c=http.client.HTTPSConnection(ip,8443,context=ctx,timeout=3)
c.request("GET","/anything-else")
r=c.getresponse()
assert r.status==404 and r.read()==b""
c.close()
try:
    with socket.create_connection((ip,8443),timeout=3) as raw:
        with ctx.wrap_socket(raw,server_hostname="wrong.fixture.test"):
            raise AssertionError("incorrect SAN accepted")
except ssl.SSLCertVerificationError:
    pass
print("ALLOWED_TLS_FINGERPRINT_SAN_CHALLENGE_OK")
PY
    dock run --rm -i --name "$NAME-client-denied" --label "wokker.https-preflight=$nonce" \
        --network "$NAME" --ip "$disallowed" --user 10001:10001 --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --mount "type=bind,src=$work/server.crt,dst=/fixture/server.crt,readonly" \
        "$IMAGE" python -B - "$server_ip" <<'PY'
import socket,ssl,sys
ctx=ssl.create_default_context(cafile="/fixture/server.crt")
try:
    with socket.create_connection((sys.argv[1],8443),timeout=3) as raw:
        with ctx.wrap_socket(raw,server_hostname=sys.argv[1]):
            raise AssertionError("unapproved raw peer reached TLS")
except (ssl.SSLError,ConnectionResetError,BrokenPipeError):
    print("UNAPPROVED_PEER_REFUSED_BEFORE_TLS")
PY
    printf 'LOCAL_FIXTURE_ZERO_HOST_PORT_OK\n'
fi
# Container's independent alarm exits even if this shell is killed. Wait is
# bounded by the fixed TTL; --rm removes only this container on exit.
code=$(dock wait "$cid")
[[ $code == 0 ]] || die 'temporary TLS process failed'
for i in {1..20}; do
    remains=$(dock ps -aq --filter "label=wokker.https-preflight=$nonce")
    [[ -z $remains ]] && break
    sleep 0.2
done
[[ -z $remains ]] || die 'fixture process did not self-remove'
port_guard
printf 'HTTPS_PREFLIGHT_TTL_EXIT_OK\n'
