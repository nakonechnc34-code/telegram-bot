#requires -Version 5.1
param(
    [switch]$LoadFixtureOnly,
    [switch]$TestOnly,[switch]$LocalFixture,[switch]$ApprovedPublicSynthetic,
    [switch]$PrivateFilesReviewed,[switch]$Upload,[switch]$Download,
    [string]$Directory,[string]$ServerIp,[int]$Port,[long]$ExpiresUnix,
    [string]$RunId,[int]$ArtifactSize,[string]$ArtifactSha256,
    [string]$CaSha256,[string]$ServerSha256,[string]$ClientSha256,[string]$ClientThumbprint
)
$ErrorActionPreference='Stop'
function Test-SyntheticPrivateDirectory51([string]$Path) {
    $full=[IO.Path]::GetFullPath($Path)
    if ($Path -cnotmatch '\A[A-Za-z]:\\' -or -not [IO.Path]::IsPathRooted($Path) -or $full -cne $Path -or -not [IO.Directory]::Exists($full) -or ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($full))).DriveType -ne [IO.DriveType]::Fixed) { throw 'HOLD: directory' }
    $item=Get-Item -LiteralPath $full
    while ($null -ne $item) {
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'HOLD: reparse directory' }
        $item=$item.Parent
    }
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $allowed=@($sid,'S-1-5-18','S-1-5-32-544')
    $acl=Get-Acl -LiteralPath $full
    if (-not $acl.AreAccessRulesProtected -or $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid) { throw 'HOLD: directory ACL' }
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow -and $allowed -notcontains $rule.IdentityReference.Value) { throw 'HOLD: directory ACL' }
    }
    return $full
}
function Test-SyntheticPrivateFile51([string]$Path) {
    $item=Get-Item -LiteralPath $Path
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'HOLD: reparse file' }
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $allowed=@($sid,'S-1-5-18','S-1-5-32-544')
    $acl=Get-Acl -LiteralPath $Path
    if ($allowed -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value) { throw 'HOLD: file owner' }
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow -and $allowed -notcontains $rule.IdentityReference.Value) { throw 'HOLD: file ACL' }
    }
}
if (-not ('SyntheticTransfer51' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;

public static class SyntheticTransfer51 {
    const int Limit=4*1024*1024;
    static string Hash(byte[] b) { using(SHA256 h=SHA256.Create()) return BitConverter.ToString(h.ComputeHash(b)).Replace("-","").ToLowerInvariant(); }
    static bool Hex(string x,int n) { return x!=null && Regex.IsMatch(x,@"\A[0-9a-f]{"+n+@"}\z"); }
    static void Check(bool ok) { if(!ok) throw new InvalidDataException(); }
    static long Now() { return DateTimeOffset.UtcNow.ToUnixTimeSeconds(); }
    static int Remaining(Stopwatch sw,long expires) {
        long left=Math.Min(240000-sw.ElapsedMilliseconds,(expires-Now())*1000);
        if(left<=0) throw new TimeoutException();
        return (int)Math.Min(left,5000);
    }
    static byte[] ReadFixed(string path,int bound) {
        Check((File.GetAttributes(path)&FileAttributes.ReparsePoint)==0);
        using(FileStream f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read)) {
            Check(f.Length>0 && f.Length<=bound);
            byte[] data=new byte[(int)f.Length]; int off=0;
            while(off<data.Length) { int n=f.Read(data,off,data.Length-off); Check(n>0); off+=n; }
            Check(f.ReadByte()<0); return data;
        }
    }
    static void WriteOnce(string path,byte[] data) {
        using(FileStream f=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
            f.Write(data,0,data.Length); f.Flush(true);
        }
    }
    static bool NoAia(X509Certificate2 c) {
        foreach(X509Extension e in c.Extensions)
            if(e.Oid.Value=="1.3.6.1.5.5.7.1.1" || e.Oid.Value=="2.5.29.31") return false;
        return true;
    }
    static bool Eku(X509Certificate2 c,string purpose) {
        int count=0;
        foreach(X509Extension e in c.Extensions) if(e.Oid.Value=="2.5.29.37") {
            X509EnhancedKeyUsageExtension x=new X509EnhancedKeyUsageExtension(e,e.Critical);
            foreach(Oid o in x.EnhancedKeyUsages) { if(o.Value!=purpose) return false; count++; }
        }
        return count==1;
    }
    static bool Ca(X509Certificate2 c,bool intended) {
        int found=0;
        foreach(X509Extension e in c.Extensions) if(e.Oid.Value=="2.5.29.19") {
            found++; if(new X509BasicConstraintsExtension(e,e.Critical).CertificateAuthority!=intended) return false;
        }
        return found==1;
    }
    static bool IpSan(X509Certificate2 leaf,IPAddress ip) {
        byte[] b=ip.GetAddressBytes(); if(b.Length!=4) return false;
        byte[] expected=new byte[]{0x30,0x06,0x87,0x04,b[0],b[1],b[2],b[3]};
        int found=0;
        foreach(X509Extension e in leaf.Extensions) if(e.Oid.Value=="2.5.29.17") {
            found++; if(Convert.ToBase64String(e.RawData)!=Convert.ToBase64String(expected)) return false;
        }
        return found==1;
    }
    static bool Chain(X509Certificate2 leaf,X509Certificate2 root,string purpose) {
        if(!NoAia(leaf)||!NoAia(root)||!Ca(root,true)||!Ca(leaf,false)||!Eku(leaf,purpose)) return false;
        using(X509Chain chain=new X509Chain()) {
            chain.ChainPolicy.ExtraStore.Add(root);
            chain.ChainPolicy.VerificationFlags=X509VerificationFlags.AllowUnknownCertificateAuthority;
            chain.ChainPolicy.RevocationMode=X509RevocationMode.NoCheck;
            chain.ChainPolicy.UrlRetrievalTimeout=TimeSpan.FromSeconds(1);
            chain.ChainPolicy.ApplicationPolicy.Add(new Oid(purpose));
            if(!chain.Build(leaf)||chain.ChainElements.Count!=2||
               Hash(chain.ChainElements[0].Certificate.RawData)!=Hash(leaf.RawData)||
               Hash(chain.ChainElements[1].Certificate.RawData)!=Hash(root.RawData)) return false;
            foreach(X509ChainStatus status in chain.ChainStatus)
                if(status.Status!=X509ChainStatusFlags.NoError&&status.Status!=X509ChainStatusFlags.UntrustedRoot) return false;
            foreach(X509ChainElement element in chain.ChainElements)
                foreach(X509ChainStatus status in element.ChainElementStatus)
                    if(status.Status!=X509ChainStatusFlags.NoError&&status.Status!=X509ChainStatusFlags.UntrustedRoot) return false;
            return true;
        }
    }
    static X509Certificate2 Root(string path,string pin) {
        byte[] b=ReadFixed(path,65536); Check(Hex(pin,64)&&Hash(b)==pin);
        X509Certificate2 root=new X509Certificate2(b); Check(!root.HasPrivateKey&&Ca(root,true)&&NoAia(root)&&Hash(root.RawData)==pin); return root;
    }
    static bool NonExportable(X509Certificate2 c) {
        if(!c.HasPrivateKey) return false;
        using(RSA key=RSACertificateExtensions.GetRSAPrivateKey(c)) {
            RSACng rsa=key as RSACng;
            return rsa!=null && !rsa.Key.IsMachineKey && rsa.Key.ExportPolicy==CngExportPolicies.None &&
                rsa.Key.Provider.Provider=="Microsoft Software Key Storage Provider";
        }
    }
    static X509Certificate2 Client(string thumb,string pin,X509Certificate2 root,string subject) {
        Check(Hex(thumb,40)&&Hex(pin,64));
        using(X509Store store=new X509Store(StoreName.My,StoreLocation.CurrentUser)) {
            store.Open(OpenFlags.ReadOnly|OpenFlags.OpenExistingOnly);
            X509Certificate2 chosen=null;
            foreach(X509Certificate2 c in store.Certificates)
                if(String.Equals(c.Thumbprint,thumb,StringComparison.OrdinalIgnoreCase)) {
                    Check(chosen==null&&Hash(c.RawData)==pin&&c.Subject==subject&&NonExportable(c)&&Chain(c,root,"1.3.6.1.5.5.7.3.2"));
                    chosen=new X509Certificate2(c);
                }
            Check(chosen!=null); return chosen;
        }
    }
    public static bool VerifyIssued(string caPath,string caPin,string certPath,string certPin,string subject) {
        try {
            using(X509Certificate2 root=Root(caPath,caPin))
            using(X509Certificate2 leaf=new X509Certificate2(ReadFixed(certPath,65536))) {
                return !leaf.HasPrivateKey&&Hash(leaf.RawData)==certPin&&leaf.Subject==subject&&Chain(leaf,root,"1.3.6.1.5.5.7.3.2");
            }
        } catch { return false; }
    }
    public static bool VerifyInstalled(string caPath,string caPin,string thumb,string pin,string subject) {
        try { using(X509Certificate2 root=Root(caPath,caPin)) using(X509Certificate2 client=Client(thumb,pin,root,subject)) return client!=null; }
        catch { return false; }
    }
    public static string InstalledGate(string caPath,string caPin,string thumb,string pin,string subject) {
        try {
            using(X509Certificate2 root=Root(caPath,caPin))
            using(X509Store store=new X509Store(StoreName.My,StoreLocation.CurrentUser)) {
                store.Open(OpenFlags.ReadOnly|OpenFlags.OpenExistingOnly);
                foreach(X509Certificate2 c in store.Certificates) if(String.Equals(c.Thumbprint,thumb,StringComparison.OrdinalIgnoreCase)) {
                    if(Hash(c.RawData)!=pin) return "leaf-pin";
                    if(c.Subject!=subject) return "subject";
                    if(!c.HasPrivateKey) return "no-private-key";
                    using(RSA key=RSACertificateExtensions.GetRSAPrivateKey(c)) {
                        RSACng rsa=key as RSACng;
                        if(rsa==null) return "not-cng";
                        if(rsa.Key.IsMachineKey) return "machine-key";
                        if(rsa.Key.ExportPolicy!=CngExportPolicies.None) return "export-policy-nonzero";
                        if(rsa.Key.Provider.Provider!="Microsoft Software Key Storage Provider") return "provider";
                    }
                    if(!Chain(c,root,"1.3.6.1.5.5.7.3.2")) return "installed-chain";
                    return "installed-unverified";
                }
                return "store-not-found";
            }
        } catch { return "store-check-error"; }
    }
    // Narrow DER parser for the exact certreq PKCS#10 RSA/SHA256 fixture.
    // No private key serialization or export. Public RSA parameters only.
    sealed class DerNode {
        public byte[] Raw, Value;
        public DerNode(byte[] raw,byte[] value) { Raw=raw; Value=value; }
    }
    sealed class Der {
        readonly byte[] b;
        int p;
        public Der(byte[] input) { b=input; }
        public bool End { get { return p==b.Length; } }
        public DerNode Take(int tag) {
            int start=p; Check(p+2<=b.Length&&b[p++]==tag);
            int length=b[p++];
            if((length&128)!=0) {
                int count=length&127; Check(count>=1&&count<=3&&p+count<=b.Length&&b[p]!=0);
                length=0; for(int i=0;i<count;i++) length=(length<<8)|b[p++];
                Check(length>=128);
            }
            Check(length>=0&&length<=b.Length-p);
            byte[] value=new byte[length]; Buffer.BlockCopy(b,p,value,0,length); p+=length;
            byte[] raw=new byte[p-start]; Buffer.BlockCopy(b,start,raw,0,raw.Length);
            return new DerNode(raw,value);
        }
    }
    static bool Same(byte[] a,byte[] b) { return a!=null&&b!=null&&Convert.ToBase64String(a)==Convert.ToBase64String(b); }
    static byte[] Positive(byte[] v) {
        Check(v.Length>0&&(v[0]&128)==0);
        if(v[0]!=0) return v;
        Check(v.Length>1&&(v[1]&128)!=0);
        byte[] ans=new byte[v.Length-1]; Buffer.BlockCopy(v,1,ans,0,ans.Length); return ans;
    }
    static byte[] Bits(byte[] v) {
        Check(v.Length>1&&v[0]==0); byte[] ans=new byte[v.Length-1]; Buffer.BlockCopy(v,1,ans,0,ans.Length); return ans;
    }
    static byte[] RequestDer(string path,string pin) {
        byte[] file=ReadFixed(path,65536); Check(Hex(pin,64)&&Hash(file)==pin);
        if(file[0]==0x30) return file;
        string pem=Encoding.ASCII.GetString(file);
        Match m=Regex.Match(pem,@"\A-----BEGIN (?<label>NEW CERTIFICATE REQUEST|CERTIFICATE REQUEST)-----\r?\n(?<body>[A-Za-z0-9+/=\r\n]+)-----END \k<label>-----\r?\n?\z");
        Check(m.Success); return Convert.FromBase64String(m.Groups["body"].Value);
    }
    static bool CngPolicy(RSACng rsa) {
        return rsa!=null&&!rsa.Key.IsMachineKey&&!rsa.Key.IsEphemeral&&rsa.Key.ExportPolicy==CngExportPolicies.None&&
            rsa.Key.Provider.Provider=="Microsoft Software Key Storage Provider"&&!String.IsNullOrEmpty(rsa.Key.UniqueName);
    }
    static bool CsrMatches(byte[] request,X509Certificate2 pending,X509Certificate2 issued,RSACng local) {
        Der top=new Der(request); Der outer=new Der(top.Take(0x30).Value); Check(top.End);
        DerNode cri=outer.Take(0x30);
        byte[] sha256Rsa={0x30,0x0d,0x06,0x09,0x2a,0x86,0x48,0x86,0xf7,0x0d,0x01,0x01,0x0b,0x05,0x00};
        Check(Same(outer.Take(0x30).Raw,sha256Rsa));
        byte[] signature=Bits(outer.Take(0x03).Value); Check(outer.End&&signature.Length==256);
        Der info=new Der(cri.Value); Check(Same(info.Take(0x02).Value,new byte[]{0}));
        byte[] subject=info.Take(0x30).Raw;
        Check(Same(subject,pending.SubjectName.RawData)&&Same(subject,issued.SubjectName.RawData));
        Der spki=new Der(info.Take(0x30).Value);
        byte[] rsaAlg={0x30,0x0d,0x06,0x09,0x2a,0x86,0x48,0x86,0xf7,0x0d,0x01,0x01,0x01,0x05,0x00};
        Check(Same(spki.Take(0x30).Raw,rsaAlg));
        Der key=new Der(Bits(spki.Take(0x03).Value)); Check(spki.End);
        Der numbers=new Der(key.Take(0x30).Value); Check(key.End);
        byte[] modulus=Positive(numbers.Take(0x02).Value), exponent=Positive(numbers.Take(0x02).Value); Check(numbers.End);
        Check(modulus.Length==256&&Same(exponent,new byte[]{1,0,1}));
        info.Take(0xa0); Check(info.End); // signed attributes, no trust in their requested policy
        RSAParameters localPub=local.ExportParameters(false);
        using(RSA leaf=RSACertificateExtensions.GetRSAPublicKey(issued))
        using(RSA requestPub=RSACertificateExtensions.GetRSAPublicKey(pending)) {
            Check(leaf!=null&&requestPub!=null);
            RSAParameters a=leaf.ExportParameters(false), b=requestPub.ExportParameters(false);
            Check(Same(modulus,localPub.Modulus)&&Same(exponent,localPub.Exponent)&&Same(modulus,a.Modulus)&&Same(exponent,a.Exponent)&&Same(modulus,b.Modulus)&&Same(exponent,b.Exponent));
            return local.VerifyData(cri.Raw,signature,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
        }
    }
    public static string AssociatePinnedLeaf(string caPath,string caPin,string csrPath,string csrPin,string certPath,string certPin,string subject) {
        string stage="issued-chain";
        try {
            using(X509Certificate2 root=Root(caPath,caPin))
            using(X509Certificate2 leaf=new X509Certificate2(ReadFixed(certPath,65536))) {
                Check(!leaf.HasPrivateKey&&Hex(certPin,64)&&Hash(leaf.RawData)==certPin&&leaf.Subject==subject&&Chain(leaf,root,"1.3.6.1.5.5.7.3.2"));
                stage="csr";
                byte[] csr=RequestDer(csrPath,csrPin);
                using(X509Store requestStore=new X509Store("REQUEST",StoreLocation.CurrentUser)) {
                    requestStore.Open(OpenFlags.ReadOnly|OpenFlags.OpenExistingOnly);
                    X509Certificate2 selected=null;
                    stage="pending-request";
                    foreach(X509Certificate2 request in requestStore.Certificates) if(request.Subject==subject) {
                        Check(selected==null&&request.HasPrivateKey); selected=request;
                    }
                    Check(selected!=null);
                    using(RSA k=RSACertificateExtensions.GetRSAPrivateKey(selected)) {
                        RSACng rsa=k as RSACng;
                        stage="nonexportable-cng"; Check(CngPolicy(rsa));
                        string keyIdentity=rsa.Key.UniqueName;
                        stage="signed-csr-key-match"; Check(CsrMatches(csr,selected,leaf,rsa));
                        stage="associate";
                        using(X509Certificate2 associated=RSACertificateExtensions.CopyWithPrivateKey(leaf,rsa)) {
                            Check(associated.HasPrivateKey&&Hash(associated.RawData)==certPin);
                            using(RSA copied=RSACertificateExtensions.GetRSAPrivateKey(associated)) {
                                RSACng same=copied as RSACng; Check(CngPolicy(same)&&same.Key.UniqueName==keyIdentity);
                            }
                            stage="personal-store";
                            using(X509Store my=new X509Store(StoreName.My,StoreLocation.CurrentUser)) {
                                my.Open(OpenFlags.ReadWrite|OpenFlags.OpenExistingOnly);
                                foreach(X509Certificate2 existing in my.Certificates)
                                    Check(existing.Subject!=subject&&!String.Equals(existing.Thumbprint,leaf.Thumbprint,StringComparison.OrdinalIgnoreCase));
                                my.Add(associated);
                            }
                            stage="reopen-same-cng";
                            using(X509Certificate2 installed=Client(leaf.Thumbprint.ToLowerInvariant(),certPin,root,subject))
                            using(RSA saved=RSACertificateExtensions.GetRSAPrivateKey(installed)) {
                                RSACng same=saved as RSACng; Check(CngPolicy(same)&&same.Key.UniqueName==keyIdentity);
                            }
                            return "PUBLIC_CERT_THUMBPRINT="+leaf.Thumbprint.ToLowerInvariant();
                        }
                    }
                }
            }
        } catch { return "HOLD: ASSOCIATION_"+stage; }
    }
    static bool PublicV4(IPAddress ip) {
        byte[] b=ip.GetAddressBytes();
        if(b.Length!=4||b[0]==0||b[0]==10||b[0]==127||b[0]>=224||b[0]==100&&b[1]>=64&&b[1]<=127||
            b[0]==169&&b[1]==254||b[0]==172&&b[1]>=16&&b[1]<=31||b[0]==192&&(b[1]==168||b[1]==0||b[1]==88&&b[2]==99)||
            b[0]==198&&(b[1]==18||b[1]==19||b[1]==51&&b[2]==100)||b[0]==203&&b[1]==0&&b[2]==113) return false;
        return true;
    }
    static byte[] Request(IPAddress ip,int port,long expires,string run,string serverPin,X509Certificate2 root,X509Certificate2 client,string method,string kind,byte[] body,int expectedSize,Stopwatch sw) {
        using(TcpClient tcp=new TcpClient(AddressFamily.InterNetwork)) {
            IAsyncResult pending=tcp.BeginConnect(ip,port,null,null);
            using(WaitHandle ready=pending.AsyncWaitHandle) { if(!ready.WaitOne(Remaining(sw,expires))) throw new TimeoutException(); tcp.EndConnect(pending); }
            using(NetworkStream net=tcp.GetStream()) {
                RemoteCertificateValidationCallback validate=delegate(object _,X509Certificate cert,X509Chain supplied,SslPolicyErrors errors) {
                    if(cert==null||supplied==null||(errors!=SslPolicyErrors.None&&errors!=SslPolicyErrors.RemoteCertificateChainErrors)) return false;
                    try { using(X509Certificate2 leaf=new X509Certificate2(cert)) return Hash(leaf.RawData)==serverPin&&IpSan(leaf,ip)&&Chain(leaf,root,"1.3.6.1.5.5.7.3.1"); }
                    catch { return false; }
                };
                LocalCertificateSelectionCallback select=delegate(object _,string target,X509CertificateCollection local,X509Certificate remote,string[] issuers) { return client; };
                using(SslStream tls=new SslStream(net,false,validate,select)) {
                    X509CertificateCollection certs=new X509CertificateCollection(); certs.Add(client);
                    IAsyncResult auth=tls.BeginAuthenticateAsClient(ip.ToString(),certs,SslProtocols.None,false,null,null);
                    using(WaitHandle done=auth.AsyncWaitHandle) { if(!done.WaitOne(Remaining(sw,expires))) throw new TimeoutException(); tls.EndAuthenticateAsClient(auth); }
                    // SslProtocols.Tls13 numeric value, absent on some .NET Framework enum versions.
                    Check(tls.IsAuthenticated&&tls.IsEncrypted&&tls.IsMutuallyAuthenticated&&(int)tls.SslProtocol==12288);
                    string header=method+" /transfer/"+run+"/"+kind+"/synthetic-archive HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n";
                    if(method=="PUT") header+="Content-Length: "+body.Length.ToString(System.Globalization.CultureInfo.InvariantCulture)+"\r\nContent-Type: application/octet-stream\r\n";
                    byte[] h=Encoding.ASCII.GetBytes(header+"\r\n");
                    tls.WriteTimeout=Remaining(sw,expires); tls.Write(h,0,h.Length);
                    for(int i=0;i<body.Length;i+=65536) { tls.WriteTimeout=Remaining(sw,expires); tls.Write(body,i,Math.Min(65536,body.Length-i)); }
                    tls.Flush();
                    List<byte> bytes=new List<byte>();
                    while(bytes.Count<8192) {
                        tls.ReadTimeout=Remaining(sw,expires); int b=tls.ReadByte(); Check(b>=0&&b<=127); bytes.Add((byte)b);
                        int n=bytes.Count; if(n>=4&&bytes[n-4]==13&&bytes[n-3]==10&&bytes[n-2]==13&&bytes[n-1]==10) break;
                    }
                    Check(bytes.Count<8192);
                    string[] lines=Encoding.ASCII.GetString(bytes.ToArray()).Split(new[]{"\r\n"},StringSplitOptions.None);
                    Check(lines.Length>=7&&lines[0].StartsWith(method=="PUT"?"HTTP/1.1 201 ":"HTTP/1.1 200 ",StringComparison.Ordinal));
                    Dictionary<string,string> fields=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
                    for(int j=1;j<lines.Length-2;j++) {
                        int sep=lines[j].IndexOf(": ",StringComparison.Ordinal); Check(sep>0);
                        string name=lines[j].Substring(0,sep), Value=lines[j].Substring(sep+2);
                        Check(!fields.ContainsKey(name)); fields.Add(name,Value);
                    }
                    Check(fields.Count==4&&fields.ContainsKey("Content-Length")&&fields.ContainsKey("Content-Type")&&fields.ContainsKey("Connection")&&fields.ContainsKey("Cache-Control")&&fields["Connection"]=="close"&&fields["Cache-Control"]=="no-store");
                    bool archive=method=="GET"&&kind=="archive";
                    Check(fields["Content-Type"]==(archive?"application/octet-stream":"application/json"));
                    int length; Check(Int32.TryParse(fields["Content-Length"],out length)&&length.ToString(System.Globalization.CultureInfo.InvariantCulture)==fields["Content-Length"]&&length>0&&(archive?length==expectedSize:length<=1024));
                    byte[] result=new byte[length]; int off=0;
                    while(off<length) { tls.ReadTimeout=Remaining(sw,expires); int n=tls.Read(result,off,Math.Min(65536,length-off)); Check(n>0); off+=n; }
                    tls.ReadTimeout=Remaining(sw,expires); Check(tls.ReadByte()<0);
                    return result;
                }
            }
        }
    }
    public static string Run(bool publicMode,bool upload,string dir,string host,int port,long expires,string run,int size,string digest,string caPin,string serverPin,string clientPin,string thumb) {
        try {
            IPAddress ip; Check(IPAddress.TryParse(host,out ip)&&ip.AddressFamily==AddressFamily.InterNetwork&&ip.ToString()==host);
            Check(publicMode?(PublicV4(ip)&&port==443):(ip.Equals(IPAddress.Loopback)&&port>=1024&&port<=65535));
            Check(Hex(run,32)&&Hex(digest,64)&&Hex(serverPin,64)&&Hex(clientPin,64)&&Hex(caPin,64)&&size>0&&size<=Limit&&expires>Now()&&expires-Now()<=240);
            Check(caPin!=serverPin&&caPin!=clientPin&&serverPin!=clientPin);
            string role=upload?"writer":"reader";
            string subject="CN=wokker-synthetic-"+run+"-"+role;
            byte[] receipt=Encoding.ASCII.GetBytes("{\"artifact\":\"synthetic-archive\",\"run_id\":\""+run+"\",\"sha256\":\""+digest+"\",\"size\":"+size.ToString(System.Globalization.CultureInfo.InvariantCulture)+"}");
            using(X509Certificate2 root=Root(Path.Combine(dir,"ca.cer"),caPin))
            using(X509Certificate2 client=Client(thumb,clientPin,root,subject)) {
                Stopwatch sw=Stopwatch.StartNew();
                if(upload) {
                    byte[] body=ReadFixed(Path.Combine(dir,"archive.enc"),Limit); Check(body.Length==size&&Hash(body)==digest);
                    WriteOnce(Path.Combine(dir,"upload.attempted"),Encoding.ASCII.GetBytes("one attempt; reconcile independently\n"));
                    byte[] result=Request(ip,port,expires,run,serverPin,root,client,"PUT","archive",body,size,sw);
                    Check(Convert.ToBase64String(result)==Convert.ToBase64String(receipt));
                    WriteOnce(Path.Combine(dir,"upload.receipt.json"),result);
                } else {
                    Check(!File.Exists(Path.Combine(dir,"download.enc"))&&!File.Exists(Path.Combine(dir,"download.receipt.json")));
                    byte[] result=Request(ip,port,expires,run,serverPin,root,client,"GET","receipt",new byte[0],size,sw);
                    Check(Convert.ToBase64String(result)==Convert.ToBase64String(receipt));
                    byte[] body=Request(ip,port,expires,run,serverPin,root,client,"GET","archive",new byte[0],size,sw);
                    Check(body.Length==size&&Hash(body)==digest);
                    WriteOnce(Path.Combine(dir,"download.enc"),body); WriteOnce(Path.Combine(dir,"download.receipt.json"),result);
                }
            }
            return "SYNTHETIC_TLS13_MTLS_DIGEST_VERIFIED";
        } catch(TimeoutException) { return "HOLD: TIMEOUT_NO_RETRY"; }
        catch(AuthenticationException) { return "HOLD: TLS_NO_RETRY"; }
        catch(IOException) { return "HOLD: IO_NO_RETRY"; }
        catch { return "HOLD: UNVERIFIED_NO_RETRY"; }
    }
}
'@
}
if ($LoadFixtureOnly) {
    if ($TestOnly -or $LocalFixture -or $ApprovedPublicSynthetic -or $Upload -or $Download -or $Directory) { throw 'HOLD: fixture scope' }
    return
}
if (-not $TestOnly -or -not $PrivateFilesReviewed -or ($LocalFixture -eq $ApprovedPublicSynthetic) -or ($Upload -eq $Download) -or -not $Directory) { Write-Output 'OFF'; exit 2 }
try {
    $full=Test-SyntheticPrivateDirectory51 $Directory
    Test-SyntheticPrivateFile51 (Join-Path $full 'ca.cer')
    if ($Upload) { Test-SyntheticPrivateFile51 (Join-Path $full 'archive.enc') }
    $result=[SyntheticTransfer51]::Run([bool]$ApprovedPublicSynthetic,[bool]$Upload,$full,$ServerIp,$Port,$ExpiresUnix,$RunId,$ArtifactSize,$ArtifactSha256,$CaSha256,$ServerSha256,$ClientSha256,$ClientThumbprint)
    Write-Output $result
    if ($result -cne 'SYNTHETIC_TLS13_MTLS_DIGEST_VERIFIED') { exit 2 }
} catch { Write-Output 'HOLD: LOCAL_GUARD'; exit 2 }
