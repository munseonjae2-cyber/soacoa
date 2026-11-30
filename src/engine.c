#include "engine.h"

static WCHAR folder[480];
static HANDLE store_mutex;

int min(int a,int b) { return a<b?a:b; }
int max(int a,int b) { return a>b?a:b; }
int absint(int x) { return x<0?-x:x; }
int boxeq(Box a,Box b) { return a.x==b.x && a.y==b.y && a.w==b.w && a.h==b.h; }
void *alloc(size_t n) { return HeapAlloc(GetProcessHeap(),0,n); }
void *grow(void *p,size_t n) { return p?HeapReAlloc(GetProcessHeap(),0,p,n):alloc(n); }
void release(void *p) { if(p) HeapFree(GetProcessHeap(),0,p); }
unsigned wlen(const WCHAR *s) { unsigned n=0; while(s && s[n]) n++; return n; }
void wcopy(WCHAR *dest,unsigned limit,const WCHAR *s) {
    unsigned n=min((int)wlen(s),(int)limit-1);
    memcpy(dest,s,n*sizeof(WCHAR)); dest[n]=0;
}
int wequal(const WCHAR *a,const WCHAR *b) { return !_wcsicmp(a,b); }
static int append(WCHAR *a,unsigned cap,const WCHAR *b) {
    unsigned n=wlen(a), amount=wlen(b);
    if(n+amount>=cap) return 0;
    wcopy(a+n,cap-n,b); return 1;
}
void wnumber(WCHAR *dst,unsigned cap,unsigned x) {
    WCHAR rev[10]; unsigned i=0, k=0;
    do { rev[i++]=(WCHAR)(L'0'+x%10); x/=10; } while(x);
    while(i && k+1<cap) dst[k++]=rev[--i];
    dst[k]=0;
}
void hex(char *dest,const unsigned char *data,unsigned n) {
    const char *v="0123456789abcdef";
    for(unsigned i=0;i<n;i++) { dest[2*i]=v[data[i]>>4]; dest[2*i+1]=v[data[i]&15]; }
    dest[2*n]=0;
}
int stopped(const volatile int *s) { return s && __atomic_load_n(s,__ATOMIC_ACQUIRE); }
void stop_set(volatile int *s,int x) { __atomic_store_n(s,x,__ATOMIC_RELEASE); }
void clear_frame(Frame *f) { release(f->pix); *f=(Frame){0}; }
void clear_shot(Shot *s) { clear_frame(&s->frame); s->bounds=(Box){0}; }
void clear_samples(Samples *s) {
    for(unsigned i=0;i<s->count;i++) clear_frame(&s->items[i].ref.image);
    release(s->items); *s=(Samples){0};
}
void clear_session(Session *s) {
    clear_shot(&s->shot); clear_samples(&s->samples);
    s->highlight=(Box){0}; s->target=(Target){0}; s->unreadable=0; s->revision++;
}

static int valid_size(int w,int h) { return w>=16 && w<=420 && h>=12 && h<=220; }
Frame crop(const Frame *f,Box a) {
    Frame out={0};
    if(!f->pix || !valid_size(a.w,a.h) || a.x<0 || a.y<0 ||
       a.x>f->w-a.w || a.y>f->h-a.h) return out;
    out=(Frame){a.w,a.h,alloc((size_t)a.w*a.h*4)};
    if(!out.pix) return (Frame){0};
    for(int y=0;y<a.h;y++) memcpy(out.pix+y*a.w,f->pix+(a.y+y)*f->w+a.x,(size_t)a.w*4);
    return out;
}
int same_image(const Frame *a,const Frame *b) {
    return a->w==b->w && a->h==b->h &&
        !memcmp(a->pix,b->pix,(size_t)a->w*a->h*4);
}
static int make_anchor(const Frame *f,const Anchor *prior,Anchor *out) {
    int best=0;
    for(int y=0;y<f->h;y++) for(int x=0;x<=f->w-8;x+=2) {
        const uint32_t *pix=f->pix+y*f->w+x;
        if(prior && ((absint(x-prior->x)<8 && absint(y-prior->y)<5) ||
                      !memcmp(prior->values,pix,32))) continue;
        int lo[3]={255,255,255}, hi[3]={0,0,0}, turns=0;
        for(int i=0;i<8;i++) {
            uint32_t p=pix[i];
            if(i && p!=pix[i-1]) turns++;
            for(int c=0;c<3;c++) {
                int ch=(p>>(8*c))&255;
                lo[c]=min(lo[c],ch); hi[c]=max(hi[c],ch);
            }
        }
        int contrast=hi[0]-lo[0]+hi[1]-lo[1]+hi[2]-lo[2], score=contrast+16*turns;
        if(turns<2 || contrast<72 || score<best) continue;
        if(score==best && (x<out->x || (x==out->x && y<out->y))) continue;
        best=score; *out=(Anchor){x,y,score,{0}}; memcpy(out->values,pix,32);
    }
    return best!=0;
}
int build_reference(Reference *ref,Frame image) {
    if(!image.pix || !valid_size(image.w,image.h)) return 0;
    ref->image=image;
    return make_anchor(&image,0,&ref->anchor[0]) &&
           make_anchor(&image,&ref->anchor[0],&ref->anchor[1]);
}
static int same_button(Box a,Box b) {
    int w=min(a.x+a.w,b.x+b.w)-max(a.x,b.x), h=min(a.y+a.h,b.y+b.h)-max(a.y,b.y);
    return w>0 && h>0 && 2*w*h>=min(a.w*a.h,b.w*b.h) &&
        absint((a.x+a.w/2)-(b.x+b.w/2))<=max(4,min(a.w,b.w)/4) &&
        absint((a.y+a.h/2)-(b.y+b.h/2))<=max(4,min(a.h,b.h)/4);
}
static Match one(const Frame *f,const Reference *r,const volatile int *stop) {
    Match m={0}; const Frame *im=&r->image;
    if(f->w<im->w || f->h<im->h) return m;
    const Anchor *a=&r->anchor[0],*b=&r->anchor[1];
    for(int y=0;y<=f->h-im->h;y++) {
        if((y&7)==0 && stopped(stop)) return (Match){0};
        const uint32_t *p=f->pix+(y+a->y)*f->w+a->x,*q=f->pix+(y+b->y)*f->w+b->x;
        for(int x=0;x<=f->w-im->w;x++) {
            if(p[x]!=a->values[0] || q[x]!=b->values[0] ||
               memcmp(p+x,a->values,32) || memcmp(q+x,b->values,32)) continue;
            int row=0;
            for(;row<im->h;row++)
                if(memcmp(f->pix+(y+row)*f->w+x,im->pix+row*im->w,(size_t)im->w*4)) break;
            if(row<im->h) continue;
            if(m.box.w) return (Match){.ambiguous=1};
            m.box=(Box){x,y,im->w,im->h};
        }
    }
    return m;
}
Match match_frame(const Frame *f,const Samples *s,int chosen,const volatile int *stop) {
    Match result={0};
    if(chosen>=0 && (unsigned)chosen>=s->count) return result;
    unsigned begin=chosen>=0?(unsigned)chosen:0, end=chosen>=0?begin+1:s->count, seen_count=0;
    Box *seen=(end>begin)?alloc((size_t)(end-begin)*sizeof(Box)):0;
    if(end>begin && !seen) return (Match){.ambiguous=1};
    for(unsigned i=begin;i<end && !stopped(stop);i++) {
        Match m=one(f,&s->items[i].ref,stop);
        if(m.ambiguous) { result=(Match){.ambiguous=1}; break; }
        if(!m.box.w) continue;
        for(unsigned j=0;j<seen_count;j++) if(!same_button(seen[j],m.box)) {
            release(seen); return (Match){.ambiguous=1};
        }
        seen[seen_count++]=m.box;
        if(m.box.w*m.box.h>result.box.w*result.box.h) { result=m; result.sample=(int)i; }
    }
    release(seen);
    return stopped(stop)?(Match){0}:result;
}

static BOOL enumerate(HWND h,LPARAM p) {
    Targets *list=(Targets *)p;
    DWORD pid=0; WCHAR title[768]={0};
    if(!IsWindowVisible(h) || !GetWindowTextW(h,title,ARR(title))) return 1;
    GetWindowThreadProcessId(h,&pid);
    if(!pid || pid==GetCurrentProcessId()) return 1;
    if(list->count==list->capacity) {
        unsigned cap=list->capacity?list->capacity*2:20;
        void *more=grow(list->items,(size_t)cap*sizeof(Target));
        if(!more) return 0;
        list->capacity=cap; list->items=more;
    }
    Target *t=&list->items[list->count++];
    memset(t,0,sizeof(*t)); t->window=h; t->pid=pid; wcopy(t->title,ARR(t->title),title);
    GetClassNameW(h,t->cls,ARR(t->cls));
    HANDLE process=OpenProcess(0x1000,0,pid);
    if(process) {
        DWORD size=ARR(t->app);
        QueryFullProcessImageNameW(process,0,t->app,&size);
        CloseHandle(process);
    }
    return 1;
}
Targets windows(void) { Targets t={0}; EnumWindows(enumerate,(LPARAM)&t); return t; }
void free_targets(Targets *t) { release(t->items); *t=(Targets){0}; }

static int initialize_store(void) {
    if(folder[0]) return 1;
    WCHAR dir[ARR(folder)]={0};
    DWORD len=GetEnvironmentVariableW(L"LOCALAPPDATA",dir,ARR(dir));
    if(!len || len>=ARR(dir) || !append(dir,ARR(dir),L"\\NextClick")) return 0;
    CreateDirectoryW(dir,0);
    if(!append(dir,ARR(dir),L"\\Samples")) return 0;
    CreateDirectoryW(dir,0);
    wcopy(folder,ARR(folder),dir);
    return 1;
}
static int lock_store(void) {
    if(!store_mutex) return 0;
    DWORD acquired=WaitForSingleObject(store_mutex,3000);
    return acquired==0 || acquired==0x80;
}
void setup_store(void) { store_mutex=CreateMutexW(0,0,L"Local\\NextClick.Samples.v2"); }

typedef struct { char magic[8]; uint32_t names,apps,classes,w,h; } Header;

static int read_sample(Session *s,const WCHAR *filename) {
    WCHAR file[600]; wcopy(file,ARR(file),folder);
    if(!append(file,ARR(file),L"\\") || !append(file,ARR(file),filename)) return 0;
    HANDLE h=CreateFileW(file,0x80000000,7,0,3,0x80,0);
    if(h==BAD_HANDLE) return 0;
    DWORD got=0;
    Header hdr={0};
    Sample out={0};
    int state=0;
    if(!ReadFile(h,&hdr,sizeof(hdr),&got,0) || got!=sizeof(hdr) ||
       memcmp(hdr.magic,"NCLICKS2",8) || !hdr.names || hdr.names>4096 ||
       !hdr.apps || hdr.apps>4096 || !hdr.classes || hdr.classes>4096 ||
       !valid_size((int)hdr.w,(int)hdr.h)) goto done;
    unsigned size=hdr.names+hdr.apps+hdr.classes;
    char *text=alloc(size);
    if(!text) goto done;
    WCHAR *app=alloc(4097*sizeof(WCHAR));
    WCHAR cls[257]={0};
    if(app && ReadFile(h,text,size,&got,0) && got==size &&
       MultiByteToWideChar(65001,8,text,(int)hdr.names,out.name,80)>0) {
        int a=MultiByteToWideChar(65001,8,text+hdr.names,(int)hdr.apps,app,4096);
        int c=MultiByteToWideChar(65001,8,text+hdr.names+hdr.apps,(int)hdr.classes,cls,256);
        if(a>0 && c>0) {
            app[a]=0; cls[c]=0;
            state=(wequal(app,s->target.app) && wequal(cls,s->target.cls))?1:2;
        }
    }
    release(app); release(text);
    if(state!=1) goto done;
    Frame im={(int)hdr.w,(int)hdr.h,alloc((size_t)hdr.w*hdr.h*4)};
    state=0; size=hdr.w*hdr.h*4;
    char extra;
    if(!im.pix || !ReadFile(h,im.pix,size,&got,0) || got!=size ||
       !ReadFile(h,&extra,1,&got,0) || got!=0) { clear_frame(&im); goto done; }
    for(unsigned i=0;i<hdr.w*hdr.h;i++) im.pix[i]&=0xffffff;
    if(!build_reference(&out.ref,im)) { clear_frame(&im); goto done; }
    if(s->samples.count==s->samples.capacity) {
        unsigned capacity=s->samples.capacity?s->samples.capacity*2:12;
        void *more=grow(s->samples.items,(size_t)capacity*sizeof(Sample));
        if(!more) { clear_frame(&im); goto done; }
        s->samples.items=more; s->samples.capacity=capacity;
    }
    wcopy(out.path,ARR(out.path),file);
    unsigned pos=s->samples.count++;
    while(pos>0 && _wcsicmp(s->samples.items[pos-1].name,out.name)>0) {
        s->samples.items[pos]=s->samples.items[pos-1]; pos--;
    }
    s->samples.items[pos]=out; state=1;
done:
    CloseHandle(h); return state!=0;
}

const WCHAR *load_samples(Session *s) {
    clear_samples(&s->samples); s->unreadable=0;
    if(!s->target.app[0] || !s->target.cls[0]) return L"대상 앱의 정보를 읽을 수 없습니다.";
    if(!lock_store()) return L"등록 이미지를 불러올 수 없습니다.";
    const WCHAR *error=0;
    if(!initialize_store()) { error=L"등록 이미지 폴더를 찾을 수 없습니다."; goto done; }
    WCHAR pattern[600];
    wcopy(pattern,ARR(pattern),folder); append(pattern,ARR(pattern),L"\\*.ncs");
    FILE_FIND result;
    HANDLE find=FindFirstFileW(pattern,&result);
    if(find!=BAD_HANDLE) {
        do { if(!(result.attr&16) && !read_sample(s,result.name)) s->unreadable++; }
        while(FindNextFileW(find,&result));
        FindClose(find);
    }
done: ReleaseMutex(store_mutex); return error;
}
const WCHAR *set_target(Session *s,const Target *t) {
    clear_session(s);
    if(!t) return 0;
    s->target=*t; return load_samples(s);
}
static int bytes_for(const WCHAR *s) {
    return WideCharToMultiByte(65001,0,s,(int)wlen(s),0,0,0,0);
}
static int write_exact(HANDLE h,const void *data,DWORD n) {
    DWORD done=0; return WriteFile(h,data,n,&done,0) && done==n;
}
const WCHAR *learn(Session *s,Box box,const WCHAR *label) {
    if(!s->target.app[0] || !s->target.cls[0]) return L"대상 앱의 정보를 읽을 수 없습니다.";
    if(!valid_size(box.w,box.h)) return L"버튼의 글자를 포함한 16×12 ~ 420×220 픽셀 영역을 선택하세요.";
    Frame image=crop(&s->shot.frame,box);
    Reference ref={0};
    const WCHAR *error=L"글자나 아이콘이 포함되도록 버튼 영역을 다시 선택하세요.";
    if(!build_reference(&ref,image)) goto image_done;
    for(unsigned i=0;i<s->samples.count;i++)
        if(same_image(&image,&s->samples.items[i].ref.image)) {
            error=L"같은 버튼 이미지가 이미 등록되어 있습니다."; goto image_done;
        }
    WCHAR name[81];
    if(label && *label) {
        unsigned n=wlen(label);
        if(n>80) { error=L"이미지 이름을 80자 이내로 입력하세요."; goto image_done; }
        wcopy(name,ARR(name),label);
    } else {
        WCHAR num[11]; wcopy(name,ARR(name),L"다음 ");
        wnumber(num,ARR(num),s->samples.count+1); append(name,ARR(name),num);
    }
    int n=bytes_for(name), a=bytes_for(s->target.app), c=bytes_for(s->target.cls);
    if(n<1 || a<1 || c<1 || n>4096 || a>4096 || c>4096) {
        error=L"이미지 이름이나 대상 앱 정보가 너무 깁니다."; goto image_done;
    }
    char *text=alloc((size_t)n+a+c);
    if(!text) { error=L"이미지를 저장할 메모리가 부족합니다."; goto image_done; }
    WideCharToMultiByte(65001,0,name,(int)wlen(name),text,n,0,0);
    WideCharToMultiByte(65001,0,s->target.app,(int)wlen(s->target.app),text+n,a,0,0);
    WideCharToMultiByte(65001,0,s->target.cls,(int)wlen(s->target.cls),text+n+a,c,0,0);
    error=L"이미지를 저장하지 못했습니다.";
    if(lock_store()) {
        GUID guid; WCHAR stem[33]; char key[33];
        if(initialize_store() && CoCreateGuid(&guid)>=0) {
            hex(key,(const unsigned char *)&guid,16);
            MultiByteToWideChar(65001,0,key,-1,stem,ARR(stem));
            WCHAR path[600], temporary[600];
            wcopy(path,ARR(path),folder); append(path,ARR(path),L"\\"); append(path,ARR(path),stem);
            wcopy(temporary,ARR(temporary),path);
            append(path,ARR(path),L".ncs"); append(temporary,ARR(temporary),L".tmp");
            HANDLE file=CreateFileW(temporary,0x40000000,0,0,1,0x80,0);
            if(file!=BAD_HANDLE) {
                Header header={{'N','C','L','I','C','K','S','2'},(uint32_t)n,(uint32_t)a,(uint32_t)c,
                               (uint32_t)image.w,(uint32_t)image.h};
                int written=write_exact(file,&header,sizeof(header)) &&
                    write_exact(file,text,(DWORD)(n+a+c)) &&
                    write_exact(file,image.pix,(DWORD)(image.w*image.h*4));
                CloseHandle(file);
                if(written && MoveFileW(temporary,path)) error=0;
                else DeleteFileW(temporary);
            }
        }
        ReleaseMutex(store_mutex);
    }
    release(text);
    if(!error) {
        error=load_samples(s);
        s->highlight=box;
    }
image_done:
    clear_frame(&image);
    return error;
}
const WCHAR *remove_sample(Session *s,int index) {
    if(index<0 || (unsigned)index>=s->samples.count) return L"삭제할 이미지를 선택하세요.";
    if(!lock_store()) return L"등록 이미지를 삭제할 수 없습니다.";
    BOOL removed=DeleteFileW(s->samples.items[index].path);
    ReleaseMutex(store_mutex);
    if(!removed) return L"등록 이미지를 삭제할 수 없습니다.";
    s->highlight=(Box){0};
    return load_samples(s);
}

static const WCHAR *bounds(const Target *t,Box *box) {
    DWORD pid=0;
    if(!t->window || !IsWindow(t->window) || !IsWindowVisible(t->window)) return L"대상 창을 다시 선택하세요.";
    GetWindowThreadProcessId(t->window,&pid);
    if(pid!=t->pid) return L"대상 창이 바뀌었습니다. 목록을 새로고침하세요.";
    if(IsIconic(t->window)) return L"최소화한 창을 먼저 복원하세요. 다른 창으로 가려도 됩니다.";
    RECT rect={0}; POINT pt={0};
    if(!GetClientRect(t->window,&rect) || !ClientToScreen(t->window,&pt) ||
       rect.right<1 || rect.bottom<1) return L"대상 창의 크기를 확인할 수 없습니다.";
    if((int64_t)rect.right*rect.bottom>36000000) return L"캡처할 창의 크기를 줄여 주세요.";
    *box=(Box){pt.x,pt.y,rect.right,rect.bottom}; return 0;
}

const WCHAR *capture(const Target *t,Shot *out,const volatile int *stop) {
    if(stopped(stop)) return L"중지했습니다.";
    Box box, check;
    const WCHAR *error=bounds(t,&box);
    if(error) return error;
    HDC screen=GetDC(0);
    if(!screen) return L"Windows 화면 장치에 접근할 수 없습니다.";
    HDC dc=CreateCompatibleDC(screen);
    BITMAPHEADER header={sizeof(header),box.w,-box.h,1,32,0,0,0,0,0,0};
    void *bits=0;
    HGDIOBJ bitmap=CreateDIBSection(screen,&header,0,&bits,0,0), original=0;
    error=L"캡처 이미지를 만들 수 없습니다.";
    if(!dc || !bitmap || !bits) goto done;
    original=SelectObject(dc,bitmap);
    if(!original || original==BAD_HANDLE) goto done;
    unsigned count=(unsigned)box.w*box.h;
    error=L"대상 앱이 창 캡처 이미지를 제공하지 않습니다.";
    const unsigned flags[]={3,1};
    for(unsigned i=0;i<ARR(flags);i++) {
        memset(bits,0,(size_t)count*4);
        if(!PrintWindow(t->window,dc,flags[i])) continue;
        GdiFlush();
        if(stopped(stop)) { error=L"중지했습니다."; goto done; }
        uint32_t *src=bits, first=src[0]&0xffffff;
        int distinct=0;
        for(unsigned p=1;p<count;p++) if((src[p]&0xffffff)!=first) { distinct=1; break; }
        if(!distinct) continue;
        error=bounds(t,&check);
        if(error) goto done;
        if(!boxeq(box,check)) { error=L"캡처 중 대상 창이 이동했습니다."; goto done; }
        uint32_t *copy=alloc((size_t)count*4);
        if(!copy) { error=L"캡처에 필요한 메모리가 부족합니다."; goto done; }
        for(unsigned p=0;p<count;p++) copy[p]=src[p]&0xffffff;
        clear_shot(out);
        *out=(Shot){{box.w,box.h,copy},box};
        break;
    }
done:
    if(original && original!=BAD_HANDLE) SelectObject(dc,original);
    if(bitmap) DeleteObject(bitmap);
    if(dc) DeleteDC(dc);
    ReleaseDC(0,screen);
    return error;
}

/* Minimal UI Automation ABI declarations for the methods used here. */
enum { UiaElementFromHandle=6, UiaPropertyCondition=23, UiaOrCondition=28,
       ElementFindAll=6, ElementPatternAs=14, ElementIsEnabled=28,
       ElementIsOffscreen=38, ElementRectangle=43, ArrayLength=3,
       ArrayElement=4, Invoke=3, Release=2 };
typedef struct { void **method; } Com;
typedef struct { uint16_t type, reserved[3]; int32_t value; uint32_t padding; uint64_t extra; } Variant;

static const GUID automation_class={0xff48dba4,0x60ef,0x4201,{0xaa,0x87,0x54,0x10,0x3e,0xef,0x59,0x4e}};
static const GUID automation_interface={0x30cbe57d,0xd9d0,0x452a,{0xab,0x13,0x7a,0xc5,0xac,0x48,0x25,0xee}};
static const GUID invoke_interface={0xfb377fbe,0x8ea6,0x46d5,{0x9c,0x73,0x64,0x99,0x64,0x2d,0x30,0x59}};

static void drop(Com *object) {
    if(object) ((uint32_t (*)(Com *))object->method[Release])(object);
}
static Com *find_invoke(HWND selected,POINT center,Box box,const volatile int *stop) {
    Com *uia=0,*root=0,*button=0,*link=0,*condition=0,*array=0,*result=0;
    if(CoCreateInstance(&automation_class,0,1,&automation_interface,(void **)&uia)<0 || !uia) goto done;
    if(((int (*)(Com *,HWND,Com **))uia->method[UiaElementFromHandle])(uia,selected,&root)<0 || !root) goto done;
    int (*property)(Com *,int,Variant,Com **)=
        (int (*)(Com *,int,Variant,Com **))uia->method[UiaPropertyCondition];
    Variant type={3,{0},50000,0,0};
    if(property(uia,30003,type,&button)<0 || !button) goto done;
    type.value=50005;
    if(property(uia,30003,type,&link)<0 || !link) goto done;
    if(((int (*)(Com *,Com *,Com *,Com **))uia->method[UiaOrCondition])(uia,button,link,&condition)<0 || !condition)
        goto done;
    if(((int (*)(Com *,int,Com *,Com **))root->method[ElementFindAll])(root,4,condition,&array)<0 || !array)
        goto done;
    int count=0;
    if(((int (*)(Com *,int *))array->method[ArrayLength])(array,&count)<0) goto done;
    for(int i=0;i<count && !stopped(stop);i++) {
        Com *element=0;
        if(((int (*)(Com *,int,Com **))array->method[ArrayElement])(array,i,&element)<0 || !element) continue;
        RECT rect={0}; BOOL enabled=0, offscreen=1;
        Com *pattern=0;
        if(((int (*)(Com *,RECT *))element->method[ElementRectangle])(element,&rect)>=0 &&
           center.x>=rect.left && center.x<rect.right && center.y>=rect.top && center.y<rect.bottom &&
           (int64_t)rect.right-rect.left<=box.w*3 && (int64_t)rect.bottom-rect.top<=box.h*3 &&
           ((int (*)(Com *,BOOL *))element->method[ElementIsEnabled])(element,&enabled)>=0 && enabled &&
           ((int (*)(Com *,BOOL *))element->method[ElementIsOffscreen])(element,&offscreen)>=0 && !offscreen) {
            ((int (*)(Com *,int,const GUID *,void **))element->method[ElementPatternAs])
                (element,10000,&invoke_interface,(void **)&pattern);
        }
        drop(element);
        if(!pattern) continue;
        if(result) { drop(pattern); drop(result); result=0; break; }
        result=pattern;
    }
done:
    drop(array); drop(condition); drop(link); drop(button); drop(root); drop(uia);
    return result;
}

static const WCHAR *verify_click(const Target *t,Box area,Box selected,const Samples *samples,
                                  int chosen,const volatile int *stop) {
    Shot verified={0};
    const WCHAR *error=capture(t,&verified,stop);
    if(error) return error;
    Match now=match_frame(&verified.frame,samples,chosen,stop);
    Box check;
    int same=boxeq(verified.bounds,area) && !now.ambiguous && boxeq(now.box,selected);
    clear_shot(&verified);
    if(stopped(stop)) return L"중지했습니다.";
    if(!same) return L"클릭 직전에 버튼 위치가 바뀌었습니다. 다시 인식하세요.";
    error=bounds(t,&check);
    if(error) return error;
    if(!boxeq(check,area)) return L"대상 창 위치가 바뀌었습니다.";
    return 0;
}

const WCHAR *press(const Target *t,Box area,Box selected,const Samples *samples,
                   int chosen,const volatile int *stop) {
    POINT screen={area.x+selected.x+selected.w/2,area.y+selected.y+selected.h/2}, local={0};
    if(!IsWindowEnabled(t->window)) return L"대상 앱의 대화상자를 확인하세요.";
    const WCHAR *error=0;
    int initialized=CoInitializeEx(0,0)>=0;
    Com *invoke=initialized?find_invoke(t->window,screen,selected,stop):0;
    int dispatched=0;
    error=verify_click(t,area,selected,samples,chosen,stop);
    if(!error && stopped(stop)) error=L"중지했습니다.";
    if(!error && invoke) {
        dispatched=1;
        if(((int (*)(Com *))invoke->method[Invoke])(invoke)<0)
            error=L"대상 앱이 UI 자동화 요청을 처리하지 못했습니다.";
    }
    drop(invoke);
    if(initialized) CoUninitialize();
    if(error || dispatched) return error;
    HWND child=t->window;
    if(!IsWindowEnabled(child)) return L"대상 앱의 대화상자를 확인하세요.";
    for(int depth=0;;depth++) {
        local=screen;
        if(depth>=64 || !ScreenToClient(child,&local)) return L"대상 창의 클릭 위치를 확인할 수 없습니다.";
        HWND hit=ChildWindowFromPointEx(child,local,5);
        if(!hit || hit==child) break;
        child=hit;
    }
    if(GetAncestor(child,2)!=t->window || !IsWindowEnabled(child) || !IsWindowVisible(child) ||
       local.x<0 || local.y<0 || local.x>32767 || local.y>32767)
        return L"선택한 컨트롤에 클릭을 보낼 수 없습니다.";
    if(stopped(stop)) return L"중지했습니다.";
    LPARAM packed=(local.y<<16)|local.x;
    if(!PostMessageW(child,0x0201,1,packed)) return L"대상 앱이 클릭 메시지를 받지 못했습니다.";
    if(!PostMessageW(child,0x0202,0,packed)) return L"마우스 해제 메시지를 보내지 못했습니다.";
    return 0;
}

const WCHAR *test_once(Session *s,int chosen,volatile int *stop) {
    const WCHAR *error=capture(&s->target,&s->shot,stop);
    if(error) return error;
    s->revision++;
    Match m=match_frame(&s->shot.frame,&s->samples,chosen,stop);
    s->highlight=m.box;
    if(stopped(stop)) return L"중지했습니다.";
    if(m.ambiguous) return L"여러 위치에서 일치했습니다. 이미지 하나를 골라 다시 확인하세요.";
    return m.box.w?0:L"등록 이미지와 일치하는 버튼을 찾지 못했습니다.";
}

static const WCHAR *run_loop(Session *s,int chosen,volatile int *stop) {
    uint64_t deadline=GetTickCount64()+20000;
    Box previous={0}, old_bounds={0};
    s->highlight=(Box){0};
    while(!stopped(stop)) {
        const WCHAR *error=capture(&s->target,&s->shot,stop);
        if(error) return error;
        s->revision++;
        Match m=match_frame(&s->shot.frame,&s->samples,chosen,stop);
        if(stopped(stop)) break;
        if(m.ambiguous) return L"여러 위치에서 일치했습니다. 이미지 하나를 골라 다시 확인하세요.";
        if(GetTickCount64()>=deadline) return L"20초 안에 안정적으로 인식하지 못했습니다.";
        if(m.box.w && boxeq(previous,m.box) && boxeq(old_bounds,s->shot.bounds)) {
            s->highlight=m.box;
            return press(&s->target,s->shot.bounds,m.box,&s->samples,chosen,stop);
        }
        previous=m.box; old_bounds=s->shot.bounds;
        for(int i=0;i<8 && !stopped(stop);i++) Sleep(50);
    }
    return L"중지했습니다.";
}


const WCHAR *run_once(Session *s,int chosen,volatile int *stop) {
    static volatile int running;
    int idle=0;
    if(!__atomic_compare_exchange_n(&running,&idle,1,0,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE))
        return L"다른 자동 클릭 작업이 진행 중입니다.";
    const WCHAR *status=run_loop(s,chosen,stop);
    stop_set(&running,0);
    return status;
}
