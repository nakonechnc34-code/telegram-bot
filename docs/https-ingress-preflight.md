# Temporary public HTTPS ingress preflight (synthetic only)

Public test requires **separate owner approval**. This is not a WOKKER release, migration, proxy for blocked services, SSH access, database exposure, permanent certificate or DNS configuration. Never run on a host with existing 443 service or fixture resources. No real data, credentials, WOKKER code, provider API, third-party callback or external request from the test server. AdminVPS describes normal web TCP 80/443 setup in its [Nginx VPS guide](https://adminvps.ru/blog/kak-ustanovit-i-nastroit-veb-server-nginx-na-ubuntu/); this does not prove that the specific service's inbound web ports work. Test 443 only. Do not change firewall/provider policy or use it to bypass other blocked ports.

Prerequisite: local rootful Docker server 26+, Linux amd64, Python3/OpenSSL/iproute2, and a verified globally routable IPv4 actually assigned to a guest interface, plus one to three exact previously verified global public client IPv4 addresses. No CIDR, no wildcard, no host/private allowlist exception, no DNS/forwarded-header trust. If peer source IP is translated by Docker/network, the pre-TLS allowlist fails closed; do not broaden it simply to make the test pass. Obtain the actual client public egress addresses by already authorized methods **before** binding. The dedicated bridge is normal only for the public ingress test (Docker-managed publish rules may be created temporarily); no manual firewall changes or port forwarding to any other service. If public exposure or temporary Docker publish is not approved, do not run the public branch.

After downloading the exact checked script, independently verify its SHA256 shown by the release operator. Then run one simple invocation:

    bash /root/wokker-https-test.sh --test-only --public-ingress --approved-web-only --ip PUBLIC-IP --allow CLIENT-IP --allow SECOND-CLIENT-IP

Single input and two client input variants are supported; use real verified addresses, not placeholders. The explicit --approved-web-only flag is mandatory after separate owner authorization. Public mode additionally requires an otherwise empty Docker host (only default networks) and read-only neutral-host-policy proof immediately before publication: UFW and firewalld inactive, exact known Docker bridge rules only, neutral host INPUT/OUTPUT, known Docker forwarding/NAT, no unqualified legacy iptables rules, and complete matching nftables/iptables chain and ordered rule-expression inventories (only observed synthesized empty ACCEPT filter INPUT/OUTPUT and NAT INPUT hooks may be absent natively; opaque xt args require identical bracketing exact iptables-nft saves; JSON stderr remains strict). Any missing inspection command, ambiguous custom rule, unrecognized native nft table, or blocking policy is HOLD; never change the firewall to pass. The script refuses any existing TCP/UDP 443 listener or Docker published binding, exact fixture container/network name, remote Docker endpoint and concurrent invocation. It does not stop or change existing services. Port 80 stays untouched. The only public bind is exact assigned IP TCP443 to an independently bounded nonroot container on 8443, using an immutable Python amd64 image digest, read-only rootfs and mounts, no Linux capabilities, no restart and 64 MiB/0.25 CPU/32 process caps. The server has no outbound code path and no application/host filesystem access other than four synthetic read-only files. The peer allowlist is checked from the real socket address before TLS; all other peers are refused. Only a random exact GET path returns one fixed synthetic challenge. No directory browsing or request logs. The independent 240-second process timer auto-exits even if the operator shell is interrupted. Root-controlled ephemeral certificate/key/config/code live in a private /run directory; cleanup verifies exact random labels and removes only its own container/network/files. No global pruning.

The console prints HTTPS_TEST_IP, CERT_SHA256 and CHALLENGE. Binding alone is not proof of external ingress. From each separately authorized client, collect the ephemeral certificate without sending an HTTP request, compare its DER SHA256 to the independently observed console fingerprint, then trust that exact certificate for an ordinary TLS connection which verifies its IP SAN and the exact challenge response. Example Python standard library test (no proxy, no redirect, no blind insecure HTTP):

    import hashlib, ssl, http.client
    ip = "VERIFIED-IP"
    expected = "CONSOLE-CERT-SHA256"
    challenge = "CONSOLE-CHALLENGE"
    # First handshake retrieves the ephemeral public certificate only.
    pem = ssl.get_server_certificate((ip, 443), timeout=5)
    assert hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() == expected
    ctx = ssl.create_default_context(cadata=pem)
    c = http.client.HTTPSConnection(ip, 443, context=ctx, timeout=5)
    c.connect()
    assert hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest() == expected
    c.request("GET", "/health/" + challenge)
    r = c.getresponse()
    assert r.status == 200 and r.read() == ("SYNTHETIC_HTTPS_OK " + challenge + "\n").encode()
    c.close()
    print("EXTERNAL_TLS_SAN_PIN_CHALLENGE_OK")

Only report verified ingress if a real authorized external client succeeds; a timeout/refusal or unavailable egress IP remains HOLD. No real site TLS, DNS/domain, certificate renewal, application, or migration is proven. After the process timer, expect HTTPS_PREFLIGHT_TTL_EXIT_OK and HTTPS_PREFLIGHT_CLEANED, verify the host listener is absent. If the shell itself is killed with SIGKILL, the container still exits and auto-removes, but the private temporary network/files may need reviewed exact-fixture cleanup; never remove unrelated resources.

CI uses the explicit --local-fixture branch: zero host ports, internal bridge, deterministic isolated client IPs, actual cert/SAN/fingerprint/challenge, wrong SAN/path refusal and unapproved source refused before TLS, independent timer, and owned-resource cleanup. CI additionally tests missing approval flag, invalid public address, occupied native listener and existing network without modifying them, synthetic neutral/blocking host-policy cases, and simulated terminal SIGHUP cleanup. The real provider routing and public 443 publication are not tested by CI; they require a separate approved host pilot.
