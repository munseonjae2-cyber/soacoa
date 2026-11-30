#include "browser.h"

extern const unsigned char browser_html[];
extern const unsigned browser_html_length;

typedef struct { char *value; size_t size,capacity; int fail; } Buffer;
static SOCKET listener=BAD_SOCKET;
static unsigned port;
static char origin[40], authority[32], secret[65];
static Session backing={0};
static Targets list={0};
static volatile int job_mode, job_stop;
static int job_sample;
static const WCHAR *job_status=L"목록에서 대상 창을 선택하세요.";
static int job_error;

static void add(Buffer *b,const char *str,size_t length) {
    if(b->fail) return;
    if(b->size+length+1>b->capacity) {
        size_t n=(b->size+length+1)*2+256;
        void *next=grow(b->value,n);
        if(!next) { b->fail=1; return; }
        b->value=next; b->capacity=n;
    }
    memcpy(b->value+b->size,str,length); b->size+=length; b->value[b->size]=0;
}
static void str(Buffer *b,const char *s) { add(b,s,strlen(s)); }
static void number(Buffer *b,int n) {
    char text[24]; int len=_snprintf(text,sizeof(text),"%d",n);
    if(len>0) add(b,text,(size_t)len);
}
static void json_text(Buffer *b,const WCHAR *wide) {
    char text[3100];
    int len=WideCharToMultiByte(65001,0,wide,(int)wlen(wide),text,sizeof(text),0,0);
    str(b,"\"");
    for(int i=0;i<len;i++) {
        unsigned char c=text[i];
        if(c=='"' || c=='\\') str(b,"\\");
        if(c>=32) add(b,text+i,1);
        else str(b," ");
    }
    str(b,"\"");
}
static int send_full(SOCKET client,const char *data,size_t len) {
    while(len) {
        int ask=(int)(len>1048576?1048576:len);
        int sent=send(client,data,ask,0);
        if(sent<=0) return 0;
        data+=sent; len-=(size_t)sent;
    }
    return 1;
}
static int response_head(SOCKET client,int code,const char *type,size_t length) {
    char header[824];
    const char *reason=code==200?"OK":code==400?"Bad Request":code==403?"Forbidden":
        code==404?"Not Found":code==409?"Conflict":"Error";
    int n=_snprintf(header,sizeof(header),
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %u\r\nConnection: close\r\n"
        "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
        "X-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\n"
        "Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n",
        code,reason,type,(unsigned)length);
    return n>0 && send_full(client,header,(size_t)n);
}
static void response(SOCKET client,int code,const char *type,const char *data,size_t len) {
    if(response_head(client,code,type,len)) send_full(client,data,len);
}
static void send_json(SOCKET client,Buffer *b) {
    if(!b->fail) response(client,200,"application/json; charset=utf-8",b->value,b->size);
    else response(client,500,"text/plain","Error",5);
    release(b->value);
}
static void report(SOCKET client,int code,const WCHAR *message) {
    Buffer b={0};
    str(&b,"{\"message\":"); json_text(&b,message); str(&b,"}");
    response(client,code,"application/json; charset=utf-8",b.value,b.size);
    release(b.value);
}
static int ci(char a,char b) {
    if(a>='A' && a<='Z') a+=32;
    if(b>='A' && b<='Z') b+=32;
    return a==b;
}
static const char *header_value(char *header,const char *key,size_t *len) {
    size_t k=strlen(key);
    const char *p=header;
    while(*p) {
        const char *next=strstr(p,"\r\n");
        if(!next) break;
        unsigned int i=0;
        while(i<k && p+i<next && ci(p[i],key[i])) i++;
        if(i==k && p+i<next && p[i]==':') {
            p+=k+1;
            while(p<next && (*p==' ' || *p=='\t')) p++;
            while(next>p && (next[-1]==' ' || next[-1]=='\t')) next--;
            *len=(size_t)(next-p); return p;
        }
        p=next+2;
    }
    *len=0; return 0;
}
static int equal_field(const char *p,size_t n,const char *expect) {
    return p && n==strlen(expect) && !memcmp(p,expect,n);
}
static int decimal(const char *p,size_t n,int fallback) {
    unsigned value=0;
    if(!p || !n || n>9) return fallback;
    for(size_t i=0;i<n;i++) {
        if(p[i]<'0' || p[i]>'9') return fallback;
        value=value*10+(unsigned)(p[i]-'0');
    }
    return (int)value;
}
static int param(const char *p,const char *key,int fallback) {
    if(!p) return fallback;
    size_t n=strlen(key);
    do {
        const char *end=strchr(p,'&');
        if(!end) end=p+strlen(p);
        if((size_t)(end-p)>n && p[n]=='=' && !memcmp(p,key,n))
            return decimal(p+n+1,(size_t)(end-p-n-1),fallback);
        p=*end?end+1:0;
    } while(p);
    return fallback;
}

static DWORD execute(void *arg) {
    int mode=(int)(intptr_t)arg;
    const WCHAR *error=0;
    if(mode==1) {
        error=capture(&backing.target,&backing.shot,&job_stop);
        if(!error) { backing.highlight=(Box){0}; backing.revision++; }
    } else if(mode==2) error=test_once(&backing,job_sample,&job_stop);
    else error=run_once(&backing,job_sample,&job_stop);
    job_error=error!=0;
    job_status=error?error:mode==1?L"미리보기에서 버튼을 드래그해 이미지로 등록하세요.":
        mode==2?L"버튼을 찾았습니다. 녹색 테두리로 위치를 확인하세요.":
        L"백그라운드 클릭을 요청했습니다. 대상 앱의 반응을 확인하세요.";
    stop_set(&job_mode,0);
    return 0;
}
static void state_json(SOCKET client) {
    Buffer out={0};
    if(stopped(&job_mode)) {
        const char *body="{\"busy\":true}";
        response(client,200,"application/json",body,strlen(body)); return;
    }
    str(&out,"{\"busy\":false,\"message\":"); json_text(&out,job_status);
    str(&out,",\"target\":"); json_text(&out,backing.target.title);
    str(&out,",\"warn\":"); str(&out,job_error?"true":"false");
    str(&out,",\"rev\":"); number(&out,(int)backing.revision);
    str(&out,",\"image\":"); str(&out,backing.shot.frame.pix?"true":"false");
    str(&out,",\"box\":["); number(&out,backing.highlight.x); str(&out,",");
    number(&out,backing.highlight.y); str(&out,","); number(&out,backing.highlight.w);
    str(&out,","); number(&out,backing.highlight.h);
    str(&out,"],\"samples\":[");
    for(unsigned i=0;i<backing.samples.count;i++) {
        if(i) str(&out,",");
        json_text(&out,backing.samples.items[i].name);
    }
    str(&out,"]}"); send_json(client,&out);
}
static void windows_json(SOCKET client) {
    Buffer out={0};
    free_targets(&list); list=windows();
    str(&out,"{\"windows\":[");
    int current=-1;
    for(unsigned i=0;i<list.count;i++) {
        if(i) str(&out,",");
        json_text(&out,list.items[i].title);
        if(backing.target.window==list.items[i].window && backing.target.pid==list.items[i].pid) current=(int)i;
    }
    if(current>=0) {
        const WCHAR *error=load_samples(&backing);
        if(error) { job_status=error; job_error=1; }
    } else if(backing.target.window) {
        set_target(&backing,0);
        job_status=L"대상 창을 다시 선택하세요."; job_error=1;
    }
    str(&out,"],\"selected\":"); number(&out,current); str(&out,"}");
    send_json(client,&out);
}
static void bitmap(SOCKET client,const Frame *f) {
    unsigned data=(unsigned)f->w*f->h*4, size=54+data;
    unsigned char header[54]={0};
    uint32_t offset=54, header_size=40, w=(uint32_t)f->w, h=(uint32_t)-f->h;
    header[0]='B'; header[1]='M'; memcpy(header+2,&size,4); memcpy(header+10,&offset,4);
    memcpy(header+14,&header_size,4); memcpy(header+18,&w,4); memcpy(header+22,&h,4);
    header[26]=1; header[28]=32; memcpy(header+34,&data,4);
    if(response_head(client,200,"image/bmp",size) && send_full(client,(const char *)header,sizeof(header)))
        send_full(client,(const char *)f->pix,data);
}
static void dispatch(SOCKET client,const char *route,char *query,const char *body,int length,int post) {
    if(!post && !strcmp(route,"/api/state")) { state_json(client); return; }
    if(post && !strcmp(route,"/api/stop")) {
        stop_set(&job_stop,1); state_json(client); return;
    }
    if(stopped(&job_mode)) { report(client,409,L"진행 중인 작업을 먼저 중지하세요."); return; }
    if(!post && !strcmp(route,"/api/windows")) { windows_json(client); return; }
    int index=param(query,"index",-1);
    if(post && !strcmp(route,"/api/target")) {
        if(index<0 || (unsigned)index>=list.count) { report(client,400,L"목록에서 대상 창을 선택하세요."); return; }
        const WCHAR *error=set_target(&backing,&list.items[index]);
        job_status=error?error:backing.samples.count?L"등록한 이미지를 불러왔습니다.":L"창을 캡처해 버튼 이미지를 등록하세요.";
        job_error=error!=0; state_json(client); return;
    }
    if(!post && !strcmp(route,"/api/preview")) {
        if(!backing.shot.frame.pix || (unsigned)param(query,"rev",-1)!=backing.revision) {
            report(client,409,L"미리보기를 다시 불러오세요."); return;
        }
        bitmap(client,&backing.shot.frame); return;
    }
    if(post && !strcmp(route,"/api/learn")) {
        Box b={param(query,"x",-1),param(query,"y",-1),param(query,"w",0),param(query,"h",0)};
        if((unsigned)param(query,"rev",-1)!=backing.revision || !backing.shot.frame.pix || length>320) {
            report(client,409,L"현재 창을 다시 캡처해 주세요."); return;
        }
        WCHAR name[81]={0};
        if(length && !MultiByteToWideChar(65001,8,body,length,name,80)) {
            report(client,400,L"이미지 이름을 80자 이내로 입력하세요."); return;
        }
        const WCHAR *error=learn(&backing,b,name);
        job_error=error!=0; job_status=error?error:L"버튼 이미지를 등록했습니다.";
        state_json(client); return;
    }
    if(post && !strcmp(route,"/api/delete")) {
        const WCHAR *error=remove_sample(&backing,index);
        job_error=error!=0; job_status=error?error:L"선택한 이미지를 삭제했습니다.";
        state_json(client); return;
    }
    int mode=0;
    if(post) mode=!strcmp(route,"/api/capture")?1:!strcmp(route,"/api/test")?2:!strcmp(route,"/api/click")?3:0;
    if(mode) {
        if(!backing.target.window || (mode!=1 && !backing.samples.count) ||
           (index>=0 && (unsigned)index>=backing.samples.count)) {
            report(client,400,L"대상 창과 등록 이미지를 확인하세요."); return;
        }
        job_sample=index;
        stop_set(&job_stop,0); stop_set(&job_mode,mode);
        HANDLE worker=CreateThread(0,0,execute,(void *)(intptr_t)mode,0,0);
        if(worker) CloseHandle(worker);
        else { stop_set(&job_mode,0); job_error=1; job_status=L"작업을 시작하지 못했습니다."; }
        state_json(client); return;
    }
    report(client,404,L"요청한 기능을 찾을 수 없습니다.");
}

static void handle_client(SOCKET client) {
    char buffer[8192], *end=0;
    int count=0, timeout=2500;
    setsockopt(client,0xffff,0x1006,(const char *)&timeout,sizeof(timeout));
    setsockopt(client,0xffff,0x1005,(const char *)&timeout,sizeof(timeout));
    while(!end && count<(int)sizeof(buffer)-1) {
        int n=recv(client,buffer+count,(int)sizeof(buffer)-1-count,0);
        if(n<=0) return;
        count+=n; buffer[count]=0; end=strstr(buffer,"\r\n\r\n");
    }
    if(!end) return;
    char *body=end+4; end[2]=0;
    char *first_end=strstr(buffer,"\r\n"), *url=strchr(buffer,' ');
    if(!first_end || !url || url>=first_end) return;
    *url++=0;
    int post=!strcmp(buffer,"POST");
    if(!post && strcmp(buffer,"GET")) { report(client,400,L"지원하지 않는 요청입니다."); return; }
    char *space=strchr(url,' ');
    if(!space || space>=first_end || *url!='/') return;
    *space=0;
    size_t n;
    char *headers=first_end+2;
    const char *value=header_value(headers,"Host",&n);
    if(!equal_field(value,n,authority)) { report(client,403,L"로컬 주소에서 다시 연결하세요."); return; }
    if(!post && !strcmp(url,"/")) {
        response(client,200,"text/html; charset=utf-8",(const char *)browser_html,browser_html_length); return;
    }
    value=header_value(headers,"X-NextClick-Key",&n);
    if(!equal_field(value,n,secret)) { report(client,403,L"실행 파일에서 브라우저를 다시 여세요."); return; }
    value=header_value(headers,"Origin",&n);
    if((post || value) && !equal_field(value,n,origin)) {
        report(client,403,L"실행 파일에서 브라우저를 다시 여세요."); return;
    }
    if(header_value(headers,"Transfer-Encoding",&n)) { report(client,400,L"요청을 읽을 수 없습니다."); return; }
    value=header_value(headers,"Content-Length",&n);
    int length=value?decimal(value,n,-1):0;
    if(length<0 || length>320 || body-buffer+length>=(int)sizeof(buffer)) {
        report(client,400,L"요청 데이터가 너무 깁니다."); return;
    }
    while(count<(int)(body-buffer)+length) {
        int got=recv(client,buffer+count,(int)(body-buffer)+length-count,0);
        if(got<=0) return;
        count+=got;
    }
    body[length]=0;
    char *query=strchr(url,'?');
    if(query) *query++=0;
    dispatch(client,url,query,body,length,post);
}

static DWORD serve(void *arg) {
    (void)arg;
    for(;;) {
        SOCKET client=accept(listener,0,0);
        if(client==BAD_SOCKET) return 0;
        handle_client(client); closesocket(client);
    }
}

int open_browser(HWND owner) {
    if(listener==BAD_SOCKET) {
        uint64_t winsock_data[64]={0};
        struct { USHORT family,port; uint32_t addr; char pad[8]; } endpoint={2,0,0,{0}};
        if(WSAStartup(0x0202,winsock_data)) return 0;
        listener=socket(2,1,6); endpoint.addr=inet_addr("127.0.0.1");
        if(listener==BAD_SOCKET || bind(listener,&endpoint,sizeof(endpoint)) || listen(listener,8)) goto close;
        int length=sizeof(endpoint);
        if(getsockname(listener,&endpoint,&length)) goto close;
        unsigned char random[32];
        if(BCryptGenRandom(0,random,sizeof(random),2)<0) goto close;
        hex(secret,random,sizeof(random)); port=ntohs(endpoint.port);
        _snprintf(authority,sizeof(authority),"127.0.0.1:%u",port);
        _snprintf(origin,sizeof(origin),"http://%s",authority);
        HANDLE thread=CreateThread(0,0,serve,0,0,0);
        if(!thread) goto close;
        CloseHandle(thread);
    }
    char url[128]; WCHAR wide[128];
    _snprintf(url,sizeof(url),"%s/#%s",origin,secret);
    MultiByteToWideChar(65001,0,url,-1,wide,ARR(wide));
    return (intptr_t)ShellExecuteW(owner,L"open",wide,0,0,1)>32;
close:
    if(listener!=BAD_SOCKET) closesocket(listener);
    listener=BAD_SOCKET;
    WSACleanup();
    return 0;
}
void stop_browser(void) { stop_set(&job_stop,1); }
