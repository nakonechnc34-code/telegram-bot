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
