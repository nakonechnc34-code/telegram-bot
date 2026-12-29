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
        [[ $# -ge 5 && $1 == --approved-web-only ]] || die 'separate owner web-publish approval flag required'
        shift
        [[ $# -ge 4 && $1 == --ip ]] || die 'usage: --test-only --public-ingress --approved-web-only --ip PUBLIC-IP --allow CLIENT-IP [--allow CLIENT-IP]'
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
    if [[ -n ${waiter:-} ]]; then wait "$waiter" 2>/dev/null || true; fi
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
trap 'exit 129' HUP
ver=$(dock version --format '{{.Server.Version}}')
[[ $(printf '%s\n' 26.0.0 "$ver" | sort -V | head -n1) == 26.0.0 ]] || die 'Docker server 26+ required'
[[ $(dock info --format '{{.OSType}} {{.Architecture}}') == 'linux x86_64' ]] || die 'local linux amd64 Docker required'
# Guard all names and any host TCP/UDP 443 listeners; no existing process is stopped.
dock ps -a --format '{{.Names}}' > "$work/container-names"
dock network ls --format '{{.Name}}' > "$work/network-names"
! grep -Eq "^$NAME($|-|_)" "$work/container-names" || die 'existing HTTPS fixture container'
! grep -Fxq "$NAME" "$work/network-names" || die 'existing HTTPS fixture network'
if (( public )); then
    [[ ! -s "$work/container-names" ]] || die 'public test requires empty Docker host'
    [[ $(sort "$work/network-names") == "$(printf 'bridge\nhost\nnone')" ]] || die 'public test requires only default Docker networks'
fi
port_guard() {
    tcp=$(ss -H -ltn 'sport = :443')
    udp=$(ss -H -lun 'sport = :443')
    [[ -z $tcp && -z $udp ]] || die 'existing host 443 listener'
    dock ps --format '{{.Ports}}' > "$work/published-ports"
    ! grep -Eq '(^|[ :])443->' "$work/published-ports" || die 'existing Docker 443 binding'
}
port_guard
cat > "$work/policy.py" <<'POLICY'
# Read-only proof of an empty Docker host's neutral inbound host policy.
import collections,ipaddress,json,os,re,shlex,shutil,subprocess,sys
from pathlib import Path
DOCKER_CHAINS={"DOCKER","DOCKER-USER","DOCKER-FORWARD","DOCKER-BRIDGE","DOCKER-CT",
               "DOCKER-ISOLATION-STAGE-1","DOCKER-ISOLATION-STAGE-2"}
BASE={"filter":{"INPUT","FORWARD","OUTPUT"},"nat":{"PREROUTING","INPUT","OUTPUT","POSTROUTING"}}
def fail():
    raise ValueError("unqualified host firewall")
def run(argv):
    p=subprocess.run(argv,env={"PATH":os.environ["PATH"],"LC_ALL":"C"},capture_output=True,timeout=8)
    if p.returncode or p.stderr or len(p.stdout)>1024*1024:
        fail()
    return p.stdout.decode("utf-8")
def parse_save(source):
    parsed={}
    table=None
    for line in source.splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("*"):
            if table is not None or line[1:] not in BASE or line[1:] in parsed:
                fail()
            table=line[1:]
            parsed[table]={"chains":{},"rules":[]}
        elif line=="COMMIT":
            if table is None:
                fail()
            table=None
        elif table is not None and line.startswith(":"):
            parts=line[1:].split()
            if len(parts)!=3 or parts[0] in parsed[table]["chains"]:
                fail()
            parsed[table]["chains"][parts[0]]=parts[1]
        elif table is not None and line.startswith("-A "):
            parts=tuple(shlex.split(line))
            if len(parts)<4 or parts[1] not in parsed[table]["chains"]:
                fail()
            parsed[table]["rules"].append(parts)
        else:
            fail()
    if table is not None:
        fail()
    return parsed
def valid_rules(bridges):
    rules={"filter":set(),"nat":set()}
    def add(table,chain,tail):
        rules[table].add(tuple(("-A "+chain+" "+tail).split()))
    for chain in ("DOCKER-USER","DOCKER-FORWARD","DOCKER-ISOLATION-STAGE-1"):
        add("filter","FORWARD","-j "+chain)
    for chain in ("DOCKER-CT","DOCKER-ISOLATION-STAGE-1","DOCKER-BRIDGE"):
        add("filter","DOCKER-FORWARD","-j "+chain)
    for chain in ("DOCKER-USER","DOCKER-ISOLATION-STAGE-1","DOCKER-ISOLATION-STAGE-2"):
        add("filter",chain,"-j RETURN")
    add("nat","PREROUTING","-m addrtype --dst-type LOCAL -j DOCKER")
    for excluded in ("","! -d 127.0.0.0/8 ","! -d ::1/128 "):
        add("nat","OUTPUT",excluded+"-m addrtype --dst-type LOCAL -j DOCKER")
    for b,subnets in bridges.items():
        for states in ("RELATED,ESTABLISHED","ESTABLISHED,RELATED"):
            for chain in ("FORWARD","DOCKER-CT"):
                add("filter",chain,f"-o {b} -m conntrack --ctstate {states} -j ACCEPT")
        for chain in ("FORWARD","DOCKER-BRIDGE"):
            add("filter",chain,f"-o {b} -j DOCKER")
        for chain in ("FORWARD","DOCKER-FORWARD"):
            for tail in (f"-i {b} ! -o {b} -j ACCEPT",f"-i {b} -o {b} -j ACCEPT",f"-i {b} -j ACCEPT"):
                add("filter",chain,tail)
        add("filter","DOCKER-ISOLATION-STAGE-1",f"-i {b} ! -o {b} -j DOCKER-ISOLATION-STAGE-2")
        add("filter","DOCKER-ISOLATION-STAGE-2",f"-o {b} -j DROP")
        add("filter","DOCKER",f"! -i {b} -o {b} -j DROP")
        add("nat","DOCKER",f"-i {b} -j RETURN")
        for subnet in subnets:
            add("nat","POSTROUTING",f"-s {subnet} ! -o {b} -j MASQUERADE")
    return rules
def qualify_save(parsed,bridges,legacy=False):
    valid=valid_rules(bridges)
    for table,data in parsed.items():
        chains=data["chains"]
        if set(BASE[table])-set(chains):
            fail()
        if set(chains)-BASE[table]-DOCKER_CHAINS:
            fail()
        for chain,policy in chains.items():
            if chain in BASE[table]:
                if policy=="ACCEPT":
                    continue
                if (legacy or table!="filter" or chain!="FORWARD" or policy!="DROP"
                    or not any(r in (("-A","FORWARD","-j","DOCKER-USER"),("-A","FORWARD","-j","DOCKER-FORWARD")) for r in data["rules"])):
                    fail()
            elif policy!="-":
                fail()
        # Legacy tables must be neutral and entirely rule-free. Any native
        # iptables-legacy rule could precede nftables and is not qualified.
        if legacy:
            if data["rules"] or set(chains)!=BASE[table]:
                fail()
        elif any(r not in valid[table] for r in data["rules"]):
            fail()
def match(op,left,right):
    return {"match":{"op":op,"left":left,"right":right}}
def meta(key):
    return {"meta":{"key":key}}
def payload(family,field):
    return {"payload":{"protocol":family,"field":field}}
def prefix(value):
    n=ipaddress.ip_network(value)
    return {"prefix":{"addr":str(n.network_address),"len":n.prefixlen}}
def xt(kind,name):
    return {"xt":{"type":kind,"name":name}}
def jump(target):
    return {"jump":{"target":target}}
def verdict(target):
    return {target.lower():None}
COUNTER={"counter":{"packets":0,"bytes":0}}
def expected_expr(rule,family):
    """Exact native expression shape of the already-qualified iptables rule.
    Opaque xt arguments are verified by the allowlisted textual save before
    AND after the native snapshot; no unknown native expression is accepted.
    """
    t=list(rule[2:])
    out=[]
    while t and t[0]!="-j":
        neg=t[0]=="!"
        if neg:
            t.pop(0)
        if len(t)<2:
            fail()
        op="!=" if neg else "=="
        flag,value=t[:2]
        del t[:2]
        if flag in ("-i","-o"):
            out.append(match(op,meta("iifname" if flag=="-i" else "oifname"),value))
        elif flag in ("-s","-d"):
            out.append(match(op,payload(family,"saddr" if flag=="-s" else "daddr"),prefix(value)))
        elif not neg and flag=="-m" and value=="addrtype" and t[:2]==["--dst-type","LOCAL"]:
            del t[:2]
            out.append(xt("match","addrtype"))
        elif not neg and flag=="-m" and value=="conntrack" and len(t)>=2 and t[0]=="--ctstate" and t[1] in ("RELATED,ESTABLISHED","ESTABLISHED,RELATED"):
            del t[:2]
            out.append(xt("match","conntrack"))
        else:
            fail()
    if len(t)!=2 or t[0]!="-j":
        fail()
    out.append(COUNTER)
    target=t[1]
    if target=="MASQUERADE":
        out.append(xt("target","MASQUERADE"))
    elif target in DOCKER_CHAINS:
        out.append(jump(target))
    elif target in ("ACCEPT","DROP","RETURN"):
        out.append(verdict(target))
    else:
        fail()
    return out
def normal_expr(expr):
    if type(expr) is not list:
        fail()
    result=[]
    for statement in expr:
        if type(statement) is not dict or len(statement)!=1:
            fail()
        if "counter" in statement:
            c=statement["counter"]
            if type(c) is not dict or set(c)!={"packets","bytes"} or any(type(v) is not int or v<0 for v in c.values()):
                fail()
            result.append(COUNTER)
        else:
            result.append(statement)
    return result
def qualify_nft(nft,saves):
    tables=set()
    chains={}
    actual_rules=collections.defaultdict(list)
    hooks={"INPUT":"input","OUTPUT":"output","FORWARD":"forward",
           "PREROUTING":"prerouting","POSTROUTING":"postrouting"}
    for obj in nft["nftables"]:
        if set(obj)=={"metainfo"}:
            continue
        if len(obj)!=1:
            fail()
        kind,value=next(iter(obj.items()))
        if kind=="table":
            key=(value["family"],value["name"])
            if key[0] not in saves or key[1] not in saves[key[0]] or key in tables or value.get("flags"):
                fail()
            tables.add(key)
        elif kind=="chain":
            key=(value["family"],value["table"],value["name"])
            if key in chains or key[:2] not in tables:
                fail()
            policy=saves[key[0]][key[1]]["chains"].get(key[2])
            if policy is None:
                fail()
            if policy=="-":
                if "hook" in value or "policy" in value:
                    fail()
            elif (value.get("hook")!=hooks[key[2]] or value.get("policy")!=policy.lower()
                    or value.get("type")!=key[1]
                    or value.get("prio")!=(0 if key[1]=="filter" else (-100 if key[2] in ("PREROUTING","OUTPUT") else 100))):
                fail()
            chains[key]=policy
        elif kind=="rule":
            key=(value["family"],value["table"],value["chain"])
            if key not in chains:
                fail()
            actual_rules[key].append(normal_expr(value["expr"]))
        else:
            fail()
    expected_tables={(f,t) for f,v in saves.items() for t in v}
    expected_chains={(f,t,c):p for f,v in saves.items() for t,d in v.items() for c,p in d["chains"].items()}
    expected_rules=collections.defaultdict(list)
    for f,v in saves.items():
        for t,d in v.items():
            for r in d["rules"]:
                expected_rules[(f,t,r[1])].append(expected_expr(r,f))
    # iptables-nft-save synthesizes empty ACCEPT base chains for compatibility
    # even where no native hook exists. Actual Docker26/nft1.1.3 evidence:
    # filter INPUT, filter OUTPUT and nat INPUT only. Their absence cannot
    # block ingress, provided they have ACCEPT policy, zero saved rules,
    # no unexpected native tables/chains and no legacy blocking rules.
    implicit={("filter","INPUT"),("filter","OUTPUT"),("nat","INPUT")}
    missing=set(expected_chains)-set(chains)
    if any((key[1],key[2]) not in implicit or expected_chains[key]!="ACCEPT" or expected_rules.get(key)
           for key in missing):
        fail()
    represented={k:v for k,v in expected_chains.items() if k not in missing}
    if tables!=expected_tables or chains!=represented or actual_rules!=expected_rules:
        fail()
def get_bridges(path):
    out={}
    for n in json.loads(Path(path).read_text()):
        if n.get("Driver")!="bridge" or n.get("Internal") or n.get("Scope")!="local":
            fail()
        name=n.get("Options",{}).get("com.docker.network.bridge.name") or "br-"+n["Id"][:12]
        if not re.fullmatch(r"docker0|br-[0-9a-f]{12}",name) or name in out:
            fail()
        out[name]=[str(ipaddress.ip_network(c["Subnet"])) for c in n["IPAM"]["Config"]]
    if "docker0" not in out or not (1<=len(out)<=2):
        fail()
    return out
def services_inactive():
    for svc in ("ufw","firewalld"):
        p=subprocess.run(["systemctl","is-active",svc],env={"PATH":os.environ["PATH"],"LC_ALL":"C"},capture_output=True,timeout=8)
        if p.returncode not in (3,4) or p.stdout.decode().strip() not in ("inactive","unknown","failed"):
            fail()
    if shutil.which("ufw") and run(["ufw","status"]).splitlines()[0]!="Status: inactive":
        fail()
    if Path("/etc/ufw/ufw.conf").exists() and re.search(r"(?im)^\s*ENABLED\s*=\s*(?!no\s*$)\S+",Path("/etc/ufw/ufw.conf").read_text()):
        fail()
    if shutil.which("firewall-cmd"):
        p=subprocess.run(["firewall-cmd","--state"],env={"PATH":os.environ["PATH"],"LC_ALL":"C"},capture_output=True,timeout=8)
        if p.returncode==0 or (p.stdout.decode().strip()+" "+p.stderr.decode().strip()).strip()!="not running":
            fail()
def selftest():
    import copy
    bridges={"docker0":["172.17.0.0/16"]}
    # Sanitized actual Docker26/iptables-nft 1.8.11/nft1.1.3 neutral host shape.
    basic="""*filter
:INPUT ACCEPT [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
:DOCKER - [0:0]
:DOCKER-ISOLATION-STAGE-1 - [0:0]
:DOCKER-ISOLATION-STAGE-2 - [0:0]
:DOCKER-USER - [0:0]
-A FORWARD -j DOCKER-USER
-A FORWARD -j DOCKER-ISOLATION-STAGE-1
-A FORWARD -o docker0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A FORWARD -o docker0 -j DOCKER
-A FORWARD -i docker0 ! -o docker0 -j ACCEPT
-A FORWARD -i docker0 -o docker0 -j ACCEPT
-A DOCKER-ISOLATION-STAGE-1 -i docker0 ! -o docker0 -j DOCKER-ISOLATION-STAGE-2
-A DOCKER-ISOLATION-STAGE-1 -j RETURN
-A DOCKER-ISOLATION-STAGE-2 -o docker0 -j DROP
-A DOCKER-ISOLATION-STAGE-2 -j RETURN
-A DOCKER-USER -j RETURN
COMMIT
*nat
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
:DOCKER - [0:0]
-A PREROUTING -m addrtype --dst-type LOCAL -j DOCKER
-A OUTPUT ! -d 127.0.0.0/8 -m addrtype --dst-type LOCAL -j DOCKER
-A POSTROUTING -s 172.17.0.0/16 ! -o docker0 -j MASQUERADE
-A DOCKER -i docker0 -j RETURN
COMMIT
"""
    parsed=parse_save(basic)
    qualify_save(parsed,bridges)
    def denied(fn):
        try: fn()
        except ValueError: return
        raise AssertionError("blocking or ambiguous policy accepted")
    for invalid in (
        basic.replace(":INPUT ACCEPT",":INPUT DROP"),
        basic.replace("-A DOCKER-USER -j RETURN","-A DOCKER-USER -j DROP"),
        basic.replace("-A FORWARD -j DOCKER-USER","-A INPUT -j DROP"),
        basic.replace(":DOCKER-USER -",":ufw-before-input -"),
        basic.replace("-A DOCKER-USER -j RETURN","-A DOCKER-USER -s 203.0.113.1/32 -j RETURN"),
        basic.replace("--ctstate RELATED,ESTABLISHED","--ctstate NEW"),
        basic.replace("--dst-type LOCAL","--dst-type UNICAST"),
    ):
        denied(lambda:qualify_save(parse_save(invalid),bridges))
    denied(lambda:qualify_save(parsed,bridges,legacy=True))
    # Native expressions below are independent observed fixture literals,
    # not generated by expected_expr, including opaque xt compatibility.
    C={"counter":{"packets":17,"bytes":228}}
    i=meta("iifname");o=meta("oifname");d="docker0"
    native={
        ("filter","FORWARD"):[
            [C,jump("DOCKER-USER")],
            [C,jump("DOCKER-ISOLATION-STAGE-1")],
            [match("==",o,d),xt("match","conntrack"),C,verdict("ACCEPT")],
            [match("==",o,d),C,jump("DOCKER")],
            [match("==",i,d),match("!=",o,d),C,verdict("ACCEPT")],
            [match("==",i,d),match("==",o,d),C,verdict("ACCEPT")],
        ],
        ("filter","DOCKER-ISOLATION-STAGE-1"):[
            [match("==",i,d),match("!=",o,d),C,jump("DOCKER-ISOLATION-STAGE-2")],
            [C,verdict("RETURN")],
        ],
        ("filter","DOCKER-ISOLATION-STAGE-2"):[
            [match("==",o,d),C,verdict("DROP")],[C,verdict("RETURN")],
        ],
        ("filter","DOCKER-USER"):[[C,verdict("RETURN")]],
        ("nat","DOCKER"):[[match("==",i,d),C,verdict("RETURN")]],
        ("nat","POSTROUTING"):[
            [match("==",payload("ip","saddr"),{"prefix":{"addr":"172.17.0.0","len":16}}),
             match("!=",o,d),C,xt("target","MASQUERADE")]
        ],
        ("nat","PREROUTING"):[[xt("match","addrtype"),C,jump("DOCKER")]],
        ("nat","OUTPUT"):[
            [match("!=",payload("ip","daddr"),{"prefix":{"addr":"127.0.0.0","len":8}}),
             xt("match","addrtype"),C,jump("DOCKER")]
        ],
    }
    implicit={("filter","INPUT"),("filter","OUTPUT"),("nat","INPUT")}
    nft={"nftables":[{"metainfo":{"json_schema_version":1}}]}
    for table,data in parsed.items():
        nft["nftables"].append({"table":{"family":"ip","name":table}})
        for c,policy in data["chains"].items():
            if (table,c) in implicit:
                continue
            v={"family":"ip","table":table,"name":c}
            if policy!="-":
                v.update(hook=c.lower(),policy=policy.lower(),type=table,
                  prio=0 if table=="filter" else (-100 if c in ("PREROUTING","OUTPUT") else 100))
            nft["nftables"].append({"chain":v})
        for (t,c),exprs in native.items():
            if t==table:
                for expr in exprs:
                    nft["nftables"].append({"rule":{"family":"ip","table":t,"chain":c,"expr":expr}})
    saves={"ip":parsed,"ip6":{}}
    qualify_nft(nft,saves)
    # Full explicit empty ACCEPT hooks remain legitimate as well.
    full=copy.deepcopy(nft)
    for t,c in implicit:
        idx=next(j for j,v in enumerate(full["nftables"]) if v.get("table",{}).get("name")==t)+1
        full["nftables"].insert(idx,{"chain":{"family":"ip","table":t,"name":c,"hook":c.lower(),
            "policy":"accept","type":t,"prio":0 if t=="filter" else 100}})
    qualify_nft(full,saves)
    # Same counts but changed native rule/expr order, opaque xt name,
    # missing DROP or nonempty hook, new native/custom table all fail.
    bad=copy.deepcopy(nft)
    next(v["rule"] for v in bad["nftables"] if v.get("rule",{}).get("chain")=="FORWARD")["expr"][-1]={"drop":None}
    denied(lambda:qualify_nft(bad,saves))
    bad=copy.deepcopy(nft)
    next(v["rule"] for v in bad["nftables"] if v.get("rule",{}).get("chain")=="PREROUTING")["expr"][0]={"xt":{"type":"match","name":"unknown"}}
    denied(lambda:qualify_nft(bad,saves))
    bad=copy.deepcopy(nft)
    bad["nftables"]=[v for v in bad["nftables"] if not (v.get("chain",{}).get("name")=="FORWARD")]
    denied(lambda:qualify_nft(bad,saves))
    bad=copy.deepcopy(nft)
    bad["nftables"].append({"table":{"family":"inet","name":"custom"}})
    denied(lambda:qualify_nft(bad,saves))
    bad=copy.deepcopy(nft)
    r=next(v["rule"] for v in bad["nftables"] if v.get("rule",{}).get("chain")=="POSTROUTING")
    r["expr"][1]={"match":{"op":"==","left":o,"right":d}}
    denied(lambda:qualify_nft(bad,saves))
    bad=copy.deepcopy(nft)
    bad["nftables"].append({"rule":{"family":"ip","table":"filter","chain":"INPUT","expr":[C,verdict("DROP")]}})
    denied(lambda:qualify_nft(bad,saves))
    print("HOST_POLICY_SYNTHETIC_GUARDS_OK")
if sys.argv[1]=="--self-test":
    selftest()
else:
    try:
        services_inactive()
        bridges=get_bridges(sys.argv[1])
        def snapshot():
            nft_saves={}
            legacy_saves={}
            for family,command in (("ip","iptables"),("ip6","ip6tables")):
                nft_saves[family]=parse_save(run([command+"-nft-save"]))
                qualify_save(nft_saves[family],bridges)
                legacy_saves[family]=parse_save(run([command+"-legacy-save"]))
                qualify_save(legacy_saves[family],bridges,legacy=True)
            return nft_saves,legacy_saves
        first=snapshot()
        # Actual JSON mode emitted no compatibility warning. Keep strict
        # stderr refusal; text-mode warning is irrelevant to this command.
        qualify_nft(json.loads(run(["nft","-j","list","ruleset"])),first[0])
        if snapshot()!=first:
            fail()
        services_inactive()
    except Exception:
        print("HOLD: neutral non-Docker host firewall cannot be proven; no publish",file=sys.stderr)
        sys.exit(1)
    print("HOST_POLICY_NEUTRAL_READONLY_OK")
POLICY
host_policy() {
    dock network inspect bridge "$@" > "$work/bridges.json"
    python3 "$work/policy.py" "$work/bridges.json"
}
if (( public )); then
    for c in systemctl nft iptables-nft-save ip6tables-nft-save iptables-legacy-save ip6tables-legacy-save; do
        command -v "$c" >/dev/null || die "cannot verify host firewall: missing $c"
    done
    host_policy
else
    python3 "$work/policy.py" --self-test
fi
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
if (( public )); then host_policy "$NAME"; fi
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
dock wait "$cid" > "$work/exit-code" &
waiter=$!
wait "$waiter"
code=$(cat "$work/exit-code")
[[ $code == 0 ]] || die 'temporary TLS process failed'
for i in {1..20}; do
    remains=$(dock ps -aq --filter "label=wokker.https-preflight=$nonce")
    [[ -z $remains ]] && break
    sleep 0.2
done
[[ -z $remains ]] || die 'fixture process did not self-remove'
port_guard
printf 'HTTPS_PREFLIGHT_TTL_EXIT_OK\n'
