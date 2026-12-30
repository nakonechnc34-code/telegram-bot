/* Static, one-shot environment-to-pgpass bootstrap. No shell, DSN or child secret env. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/capability.h>
#include <linux/magic.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#define UID 10004
#define TMP "/run/wokker-probe"
#define STATE "/state"
#define PASSWORD "WOKKER_PROBE_PASSWORD"
extern char **environ;
static volatile sig_atomic_t stopped;
static void stop(int s) { stopped=s; }

static bool allwrite(int fd, const void *input, size_t n) {
    const char *p=input;
    while (n) {
        ssize_t z=write(fd,p,n);
        if(z<0 && errno==EINTR) continue;
        if(z<=0) return false;
        p+=z; n-=(size_t)z;
    }
    return true;
}
static bool token(char *dest,size_t cap,const char *name,bool secret) {
    const char *v=getenv(name);
    if(!v || !*v || strlen(v)>=cap) return false;
    size_t matches=0,n=strlen(name);
    for(char **e=environ; *e; ++e)
        if(!strncmp(*e,name,n) && (*e)[n]=='=') matches++;
    if(matches!=1) return false;
    for(const unsigned char *p=(const unsigned char*)v; *p; ++p) {
        if(secret ? (*p<32 || *p==127) :
           !((*p>='a'&&*p<='z')||(*p>='0'&&*p<='9')||*p=='-'||*p=='.')) return false;
    }
    memcpy(dest,v,strlen(v)+1);
    return true;
}
static void erase_environment(void) {
    /* unsetenv alone does not erase the Linux initial /proc/PID/environ bytes. */
    for(char **p=environ; p && *p; ++p) explicit_bzero(*p,strlen(*p));
    clearenv();
}
static bool runtime(void) {
    uid_t u,e,s; gid_t g,eg,sg;
    struct rlimit zero={0,0};
    struct __user_cap_header_struct h={_LINUX_CAPABILITY_VERSION_3,0};
    struct __user_cap_data_struct d[2]={{0},{0}};
    if(setrlimit(RLIMIT_CORE,&zero) || prctl(PR_SET_DUMPABLE,0,0,0,0) ||
       prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0) || getresuid(&u,&e,&s) ||
       getresgid(&g,&eg,&sg) || u!=UID || e!=UID || s!=UID ||
       g!=UID || eg!=UID || sg!=UID || syscall(SYS_capget,&h,&d) ||
       d[0].effective || d[0].permitted || d[0].inheritable ||
       d[1].effective || d[1].permitted || d[1].inheritable) return false;
    gid_t groups[64]; int count=getgroups(64,groups);
    if(count<0) return false;
    for(int i=0;i<count;i++) if(groups[i]!=UID) return false;
    struct statvfs root;
    if(statvfs("/",&root) || !(root.f_flag&ST_RDONLY)) return false;
    /* tmpfs AND process memory must not swap. Provider isolation still required. */
    FILE *f=fopen("/proc/swaps","re");
    if(!f) return false;
    char line[512];
    bool ok=fgets(line,sizeof(line),f)!=NULL && !strncmp(line,"Filename",8)
            && fgets(line,sizeof(line),f)==NULL && feof(f) && !ferror(f);
    fclose(f);
    return ok;
}
static bool mounted(const char *path) {
    FILE *f=fopen("/proc/self/mountinfo","re");
    if(!f) return false;
    char *line=NULL; size_t cap=0; bool found=false; char mount[256];
    while(getline(&line,&cap,f)>0) {
        if(sscanf(line,"%*s %*s %*s %*s %255s",mount)==1 && !strcmp(path,mount)) found=true;
    }
    free(line); fclose(f);
    return found;
}
static int dir(const char *path, bool tmp) {
    int fd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    struct stat s; struct statfs fs; struct statvfs v;
    if(fd<0) return -1;
    if(!mounted(path)||fstat(fd,&s)||s.st_uid!=UID||s.st_gid!=UID||(s.st_mode&07777)!=0700||
       fstatfs(fd,&fs)||fstatvfs(fd,&v)) goto bad;
    if(tmp) {
        if(fs.f_type!=TMPFS_MAGIC || (v.f_flag&(ST_NOSUID|ST_NODEV|ST_NOEXEC))!=(ST_NOSUID|ST_NODEV|ST_NOEXEC)) goto bad;
    } else if(fs.f_type!=EXT4_SUPER_MAGIC && fs.f_type!=XFS_SUPER_MAGIC && fs.f_type!=BTRFS_SUPER_MAGIC) goto bad;
    return fd;
bad: close(fd); return -1;
}
static bool missing(int fd,const char *name) {
    struct stat s;
    return fstatat(fd,name,&s,AT_SYMLINK_NOFOLLOW)<0 && errno==ENOENT;
}
static bool available_arm(int fd,char run[34]) {
    const char *must_not_exist[]={"schema.ok","export.attempted","upload.attempted","archive.age","probe.attempted"};
    for(size_t i=0;i<sizeof(must_not_exist)/sizeof(*must_not_exist);i++)
        if(!missing(fd,must_not_exist[i])) return false;
    int a=openat(fd,"armed",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    struct stat s;
    if(a<0) return false;
    bool ok=!fstat(a,&s) && S_ISREG(s.st_mode) && s.st_uid==UID && s.st_nlink==1 &&
            !(s.st_mode&0077) && (s.st_size==32||s.st_size==33);
    ssize_t n=ok?read(a,run,34):-1;
    close(a);
    if(n!=32 && n!=33) return false;
    if(n==33 && run[32]!='\n') return false;
    run[32]=0;
    for(int i=0;i<32;i++) if(!((run[i]>='a'&&run[i]<='f')||(run[i]>='0'&&run[i]<='9'))) return false;
    return true;
}
static bool consume(int fd,char run[34]) {
    if(!available_arm(fd,run)) return false;
    bool ok;
    int mark=openat(fd,"probe.attempted",O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(mark<0) return false;
    ok=allwrite(mark,run,32)&&!fsync(mark);
    if(close(mark)) ok=false;
    return ok && !fsync(fd);
}
static bool config_file(int dirfd,const char *name) {
    struct stat s;
    return !fstatat(dirfd,name,&s,AT_SYMLINK_NOFOLLOW)&&S_ISREG(s.st_mode)&&s.st_uid==UID
        &&s.st_nlink==1&&!(s.st_mode&0077)&&s.st_size>0&&s.st_size<=65536;
}
static bool readonly_config(void) {
    int fd=open("/config",O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0) return false;
    struct stat s; struct statvfs v;
    bool ok=!fstat(fd,&s)&&s.st_uid==UID&&s.st_gid==UID&&(s.st_mode&07777)==0700
        &&!fstatvfs(fd,&v)&&(v.f_flag&ST_RDONLY)&&config_file(fd,"source.json")&&config_file(fd,"source.crt");
    close(fd);
    return ok;
}
static bool empty_tmp(int fd) {
    return fd>=0 && missing(fd,"pgpass") && missing(fd,"source.json") && missing(fd,"source.crt");
}
static int preflight(bool ready,bool secret_absent) {
    int tmp=dir(TMP,true),state=dir(STATE,false); char run[34]={0};
    bool config=readonly_config(), empty=empty_tmp(tmp);
    bool arm=state>=0&&available_arm(state,run);
    bool ok=ready&&secret_absent&&tmp>=0&&state>=0&&config&&empty&&arm;
    printf("RUNTIME=%d SECRET_ABSENT=%d TMPFS=%d STATE=%d CONFIG_RO=%d CLEAN_TMP=%d ARMED=%d\n",
           ready,secret_absent,tmp>=0,state>=0,config,empty,arm);
    if(tmp>=0) close(tmp);
    if(state>=0) close(state);
    puts(ok?"PREFLIGHT_OK":"HOLD");
    return ok?0:1;
}
static bool pgpass(int dirfd,const char *host,const char *user,const char *pwd) {
    int fd=openat(dirfd,"pgpass",O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0) return false;
    bool ok=dprintf(fd,"%s:5432:postgres:%s:",host,user)>0;
    for(const char *p=pwd; ok && *p; ++p) {
        if(*p=='\\'||*p==':') ok=allwrite(fd,"\\",1);
        if(ok) ok=allwrite(fd,p,1);
    }
    if(ok) ok=allwrite(fd,"\n",1);
    if(close(fd)) ok=false;
    return ok;
}
static bool cleanup(int fd) {
    const char *names[]={"pgpass","source.json","source.crt"};
    bool ok=true;
    for(size_t i=0;i<sizeof(names)/sizeof(*names);i++)
        if(unlinkat(fd,names[i],0) && errno!=ENOENT) ok=false;
    return ok;
}
int main(int argc,char **argv) {
    char password[4097]={0},host[129]={0},user[65]={0},run[34]={0};
    int tmp=-1,state=-1; bool clean=false,ok=false;
    umask(077);
    /* Set nondumpable before touching the injected password. No child before wipe. */
    bool ready=runtime();
    bool probe=argc==2 && !strcmp(argv[1],"probe");
    bool inspect=argc==2 && !strcmp(argv[1],"preflight");
    bool secret_absent=!getenv(PASSWORD)&&!getenv("DATABASE_URL")&&!getenv("PGPASSWORD")&&
        !getenv("PGPASSFILE")&&!getenv("PGSERVICE")&&!getenv("PGSERVICEFILE");
    bool valid=probe && ready && !getenv("DATABASE_URL") && !getenv("PGPASSWORD") &&
        !getenv("PGPASSFILE") && !getenv("PGSERVICE") && !getenv("PGSERVICEFILE") &&
        token(host,sizeof(host),"WOKKER_PROBE_HOST",false) &&
        token(user,sizeof(user),"WOKKER_PROBE_USER",false) &&
        token(password,sizeof(password),PASSWORD,true);
    erase_environment();
    if(argc==1) { explicit_bzero(password,sizeof(password)); puts("OFF"); return 0; }
    if(inspect) { explicit_bzero(password,sizeof(password)); return preflight(ready,secret_absent); }
    if(!valid) goto end;
    struct sigaction sa={0}; sa.sa_handler=stop; sigemptyset(&sa.sa_mask);
    if(sigaction(SIGTERM,&sa,NULL)||sigaction(SIGINT,&sa,NULL)||sigaction(SIGHUP,&sa,NULL)) goto end;
    tmp=dir(TMP,true); state=dir(STATE,false);
    if(tmp<0||state<0||stopped||!readonly_config()||!empty_tmp(tmp)) goto end;
    if(!consume(state,run)) goto end;
    clean=true;
    if(!pgpass(tmp,host,user,password)) goto end;
    explicit_bzero(password,sizeof(password));
    if(stopped) goto end;
    pid_t parent=getpid();
    pid_t pid=fork();
    if(pid==0) {
        if(setpgid(0,0)||prctl(PR_SET_PDEATHSIG,SIGKILL,0,0,0)||getppid()!=parent) _exit(1);
        int null=open("/dev/null",O_RDWR|O_CLOEXEC);
        if(null<0||dup2(null,0)<0||dup2(null,1)<0||dup2(null,2)<0) _exit(1);
        close(null);
        char *const child[]={"/usr/bin/python3","-I","-B","/opt/probe/probe_adapter.py",run,host,user,NULL};
        char *const env[]={"PATH=/usr/lib/postgresql/17/bin:/usr/bin:/bin","LC_ALL=C","HOME=/nonexistent",NULL};
        execve(child[0],child,env); _exit(1);
    }
    if(pid<0) goto end;
    int status=0;
    /* child creates its own group before exec. The parent can also signal direct child. */
    while(1) {
        if(stopped) { kill(-pid,SIGKILL); kill(pid,SIGKILL); }
        pid_t ret=waitpid(pid,&status,0);
        if(ret==pid) { ok=!stopped&&WIFEXITED(status)&&WEXITSTATUS(status)==0; break; }
        if(ret<0&&errno==EINTR) continue;
        break;
    }
end:
    explicit_bzero(password,sizeof(password));
    if(clean && !cleanup(tmp)) ok=false;
    if(tmp>=0) close(tmp);
    if(state>=0) close(state);
    puts(ok?"SCHEMA_OK":"HOLD");
    return ok?0:1;
}
