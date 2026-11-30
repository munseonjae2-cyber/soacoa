#include "engine.h"
#include "browser.h"

enum { CAPTURE=100, REFRESH, WINDOW, SAMPLE, NAME, REMOVE, TEST, RUN, STOP, BROWSER, GUIDE, STATUS, TLABEL, SLABEL, NLABEL };
enum { WORK_CAPTURE=1,WORK_TEST,WORK_RUN };
static HWND main_window, picture, items[120];
static HANDLE instance, font, title_font;
static HGDIOBJ background, backdrop, white;
static Targets choices={0};
static Session state={0};
static int dpi=96, drag=0, hotkey;
static volatile int mode, cancel;
static POINT first, last;
static const WCHAR *worker_error;

static int scale(int x) { return (x*dpi+48)/96; }
static int selected(int id) { return (int)SendMessageW(items[id],0x147,0,0); }
static void info(const WCHAR *text) { SetWindowTextW(items[STATUS],text); }
static int busy(void) { return stopped(&mode); }
static void update_buttons(void) {
    int ready=!busy(), have=state.target.window!=0, samples=state.samples.count>0;
    for(int i=REFRESH;i<=NAME;i++) EnableWindow(items[i],ready);
    EnableWindow(items[CAPTURE],ready && have);
    EnableWindow(items[SAMPLE],ready && have && samples);
    EnableWindow(items[NAME],ready && have);
    EnableWindow(items[TEST],ready && samples); EnableWindow(items[RUN],ready && samples);
    EnableWindow(items[REMOVE],ready && selected(SAMPLE)>0);
    EnableWindow(items[STOP],!ready);
}
static void show_samples(void) {
    SendMessageW(items[SAMPLE],0x14b,0,0);
    const WCHAR *headline=state.samples.count?L"전체 이미지":L"등록된 이미지 없음";
    SendMessageW(items[SAMPLE],0x143,0,(LPARAM)headline);
    for(unsigned i=0;i<state.samples.count;i++)
        SendMessageW(items[SAMPLE],0x143,0,(LPARAM)state.samples.items[i].name);
    SendMessageW(items[SAMPLE],0x14e,0,0);
    InvalidateRect(picture,0,0);
    update_buttons();
}
static void choose(void) {
    int index=selected(WINDOW);
    const WCHAR *error=set_target(&state,(index>=0 && (unsigned)index<choices.count)?&choices.items[index]:0);
    show_samples();
    if(error) info(error);
    else if(state.samples.count) info(L"등록 이미지를 불러왔습니다. 인식 확인을 누르면 위치를 표시합니다.");
    else if(state.target.window) info(L"창 캡처 후 미리보기에서 ‘다음’ 버튼을 드래그하세요.");
    else info(L"목록에서 대상 창을 선택하세요.");
}
static void refresh(void) {
    HWND previous=state.target.window; DWORD pid=state.target.pid;
    free_targets(&choices);
    choices=windows();
    SendMessageW(items[WINDOW],0x14b,0,0);
    int restore=-1;
    for(unsigned i=0;i<choices.count;i++) {
        Target *t=&choices.items[i];
        SendMessageW(items[WINDOW],0x143,0,(LPARAM)t->title);
        if(t->window==previous && t->pid==pid) restore=(int)i;
    }
    SendMessageW(items[WINDOW],0x14e,(WPARAM)restore,0);
    if(restore>=0) {
        state.target=choices.items[restore];
        const WCHAR *error=load_samples(&state);
        show_samples();
        info(error?error:L"창 목록을 다시 불러왔습니다.");
    } else {
        choose();
        if(!choices.count) info(L"대상 앱을 열고 창 목록을 새로고침하세요.");
    }
}
static DWORD work(void *value) {
    int chosen=(int)(intptr_t)value, task=busy();
    if(task==WORK_CAPTURE) {
        worker_error=capture(&state.target,&state.shot,&cancel);
        if(!worker_error) { state.highlight=(Box){0}; state.revision++; }
    }
    else if(task==WORK_TEST) worker_error=test_once(&state,chosen,&cancel);
    else worker_error=run_once(&state,chosen,&cancel);
    PostMessageW(main_window,0x8001,(WPARAM)task,0);
    return 0;
}
static void start(int task) {
    if(busy() || !state.target.window || (task!=WORK_CAPTURE && !state.samples.count)) return;
    int chosen=selected(SAMPLE)-1;
    stop_set(&cancel,0); stop_set(&mode,task);
    HANDLE worker=CreateThread(0,0,work,(void *)(intptr_t)chosen,0,0);
    if(!worker) { stop_set(&mode,0); info(L"작업을 시작할 수 없습니다."); return; }
    CloseHandle(worker);
    update_buttons();
    info(task==WORK_CAPTURE?L"대상 창을 캡처하는 중입니다.":task==WORK_TEST?
         L"등록 이미지의 위치를 확인하는 중입니다.":L"최대 20초 동안 등록 이미지를 찾습니다.");
}
static void request_stop(void) {
    if(busy()) { stop_set(&cancel,1); info(L"중지했습니다. 진행 중인 창 응답을 기다리는 중입니다."); }
}
static Box display_box(void) {
    RECT r; GetClientRect(picture,&r);
    int w=state.shot.frame.w,h=state.shot.frame.h, panelw=r.right,panelh=r.bottom;
    if(!w || !h || panelw<20 || panelh<20) return (Box){0};
    double ratio=(panelw-16)/(double)w, yr=(panelh-16)/(double)h;
    if(yr<ratio) ratio=yr;
    if(ratio>1) ratio=1;
    w=max(1,(int)(w*ratio)); h=max(1,(int)(h*ratio));
    return (Box){(panelw-w)/2,(panelh-h)/2,w,h};
}
static POINT mouse_point(LPARAM p) { return (POINT){(int16_t)p,(int16_t)(p>>16)}; }
static void outline(HDC dc,int x,int y,int x2,int y2) {
    HGDIOBJ pen=CreatePen(0,2,RGB(70,245,160));
    HGDIOBJ orig=SelectObject(dc,pen), brush=SelectObject(dc,GetStockObject(5));
    Rectangle(dc,x,y,x2,y2);
    SelectObject(dc,brush); SelectObject(dc,orig); DeleteObject(pen);
}
static LRESULT paint_preview(HWND h,UINT message,WPARAM w,LPARAM l) {
    if(message==0x000f) {
        PAINT ps; HDC dc=BeginPaint(h,&ps); RECT rect; GetClientRect(h,&rect);
        FillRect(dc,&rect,backdrop);
        /* Capture workers replace the frame. While busy the preview keeps
           its background and paints the new image only after the result. */
        if(busy()) { EndPaint(h,&ps); return 0; }
        Box d=display_box();
        const Frame *f=&state.shot.frame;
        if(d.w && f->pix) {
            BITMAPHEADER bi={sizeof(bi),f->w,-f->h,1,32,0,0,0,0,0,0};
            StretchDIBits(dc,d.x,d.y,d.w,d.h,0,0,f->w,f->h,f->pix,&bi,0,0x00cc0020);
            Box b=state.highlight;
            if(b.w) outline(dc,d.x+b.x*d.w/f->w,d.y+b.y*d.h/f->h,
                            d.x+(b.x+b.w)*d.w/f->w,d.y+(b.y+b.h)*d.h/f->h);
            if(drag) outline(dc,min(first.x,last.x),min(first.y,last.y),max(first.x,last.x),max(first.y,last.y));
        } else {
            SelectObject(dc,font); SetBkMode(dc,1); SetTextColor(dc,RGB(220,233,243));
            DrawTextW(dc,L"대상 창 미리보기",-1,&rect,0x25);
        }
        EndPaint(h,&ps); return 0;
    }
    if(message==0x0201 && !busy() && state.shot.frame.pix) {
        POINT p=mouse_point(l); Box d=display_box();
        if(p.x>=d.x && p.x<d.x+d.w && p.y>=d.y && p.y<d.y+d.h) {
            first=last=p; drag=1; SetCapture(h);
        }
        return 0;
    }
    if(message==0x0200 && drag) { last=mouse_point(l); InvalidateRect(h,0,0); return 0; }
    if(message==0x0215 && drag) { drag=0; InvalidateRect(h,0,0); return 0; }
    if(message==0x0202 && drag) {
        last=mouse_point(l); drag=0; ReleaseCapture();
        if(busy()) return 0;
        Box d=display_box(); const Frame *f=&state.shot.frame;
        if(!d.w || !d.h) return 0;
        int x=(max(d.x,min(first.x,last.x))-d.x)*f->w/d.w;
        int y=(max(d.y,min(first.y,last.y))-d.y)*f->h/d.h;
        int r=((min(d.x+d.w,max(first.x,last.x))-d.x)*f->w+d.w-1)/d.w;
        int b=((min(d.y+d.h,max(first.y,last.y))-d.y)*f->h+d.h-1)/d.h;
        WCHAR name[81]={0}; GetWindowTextW(items[NAME],name,ARR(name));
        const WCHAR *error=learn(&state,(Box){x,y,r-x,b-y},name);
        if(!error) { SetWindowTextW(items[NAME],L""); show_samples(); }
        info(error?error:L"버튼 이미지를 등록했습니다. 다른 모양도 같은 방식으로 추가할 수 있습니다.");
        InvalidateRect(h,0,0); return 0;
    }
    return DefWindowProcW(h,message,w,l);
}

static HWND child(HWND h,int id,const WCHAR *cls,const WCHAR *text,DWORD style,DWORD extend) {
    HWND c=CreateWindowExW(extend,cls,text,0x50000000|style,0,0,1,1,h,(HANDLE)(intptr_t)id,instance,0);
    if(id>0) items[id]=c;
    SendMessageW(c,0x0030,(WPARAM)font,1);
    return c;
}
static void place(HWND h,int x,int y,int w,int hgt) {
    MoveWindow(h,x,scale(y),max(1,w),scale(hgt),1);
}
static void layout(HWND h) {
    RECT r; GetClientRect(h,&r);
    int p=scale(18), gap=scale(8), w=r.right-2*p, end=r.bottom;
    int label=scale(109), cw=scale(110), ref=scale(126), action=scale(94);
    place(items[1],p,12,w,34);
    place(items[TLABEL],p,55,label,30);
    place(items[WINDOW],p+label,55,w-label-cw-ref-2*gap,210);
    place(items[REFRESH],r.right-p-cw-ref-gap,54,ref,31);
    place(items[CAPTURE],r.right-p-cw,54,cw,31);
    place(items[SLABEL],p,94,label,30);
    place(items[SAMPLE],p+label,94,w-label-ref-gap,210);
    place(items[REMOVE],r.right-p-ref,93,ref,31);
    place(items[NLABEL],p,133,label,29);
    place(items[NAME],p+label,133,scale(222),28);
    place(items[GUIDE],p+label+scale(235),133,w-label-scale(235),31);
    MoveWindow(picture,p,scale(170),max(1,w),max(1,end-scale(260)),1);
    int action_y=end-scale(78);
    MoveWindow(items[TEST],p,action_y,action,scale(32),1);
    MoveWindow(items[RUN],p+action+gap,action_y,action,scale(32),1);
    MoveWindow(items[STOP],p+2*(action+gap),action_y,scale(78),scale(32),1);
    MoveWindow(items[BROWSER],r.right-p-scale(157),action_y,scale(157),scale(32),1);
    MoveWindow(items[2],p+2*(action+gap)+scale(90),action_y+scale(1),scale(206),scale(29),1);
    MoveWindow(items[STATUS],p,end-scale(38),max(1,w),scale(27),1);
}
static LRESULT window_proc(HWND h,UINT message,WPARAM w,LPARAM l) {
    switch(message) {
    case 0x0001:
        main_window=h;
        white=GetStockObject(0);
        background=CreateSolidBrush(RGB(238,243,248)); backdrop=CreateSolidBrush(RGB(22,38,56));
        font=CreateFontW(-scale(16),0,0,0,400,0,0,0,1,0,0,5,0,L"Malgun Gothic");
        title_font=CreateFontW(-scale(25),0,0,0,700,0,0,0,1,0,0,5,0,L"Malgun Gothic");
        SendMessageW(child(h,1,L"STATIC",L"창 지정 자동 클릭",0,0),0x0030,(WPARAM)title_font,1);
        child(h,TLABEL,L"STATIC",L"대상 창",0x200,0); child(h,SLABEL,L"STATIC",L"등록 이미지",0x200,0);
        child(h,NLABEL,L"STATIC",L"새 이미지 이름",0x200,0);
        child(h,WINDOW,L"COMBOBOX",L"",0x210003,0); child(h,SAMPLE,L"COMBOBOX",L"",0x210003,0);
        child(h,NAME,L"EDIT",L"",0x10080,0x200);
        SendMessageW(items[NAME],0x00c5,80,0);
        child(h,REFRESH,L"BUTTON",L"목록 새로고침",0x10000,0);
        child(h,CAPTURE,L"BUTTON",L"창 캡처",0x10000,0);
        child(h,REMOVE,L"BUTTON",L"이미지 삭제",0x10000,0);
        child(h,GUIDE,L"STATIC",L"창 캡처 후 버튼을 드래그하면 새 이미지가 등록됩니다.",0x200,0);
        picture=child(h,0,L"NC.Preview",L"",0,0);
        child(h,TEST,L"BUTTON",L"인식 확인",0x10000,0);
        child(h,RUN,L"BUTTON",L"자동 클릭",0x10000,0);
        child(h,STOP,L"BUTTON",L"중지",0x10000,0);
        child(h,BROWSER,L"BUTTON",L"브라우저로 열기",0x10000,0);
        hotkey=RegisterHotKey(h,9,0x4003,0x78);
        child(h,2,L"STATIC",hotkey?L"Ctrl+Alt+F9로 중지":L"",0x200,0);
        child(h,STATUS,L"STATIC",L"",0x200,0);
        layout(h); refresh(); return 0;
    case 0x0005:
        if(picture) layout(h);
        return 0;
    case 0x0024: {
        POINT *size=(POINT *)l;
        size[3]=(POINT){scale(870),scale(570)}; return 0;
    }
    case 0x0138:
        SetBkMode((HDC)w,1); SetTextColor((HDC)w,RGB(19,42,66));
        return (LRESULT)background;
    case 0x0133:
        return (LRESULT)white;
    case 0x0111: {
        int id=w&65535, code=(w>>16)&65535;
        if(id==STOP) { request_stop(); return 0; }
        if(id==BROWSER) {
            info(open_browser(h)?L"기본 브라우저에서 NextClick을 열었습니다.":L"브라우저 연결을 시작하지 못했습니다.");
            return 0;
        }
        if(busy()) return 0;
        if(id==WINDOW && code==1) choose();
        if(id==SAMPLE && code==1) update_buttons();
        if(id==REFRESH) refresh();
        if(id==CAPTURE) start(WORK_CAPTURE);
        if(id==TEST) start(WORK_TEST);
        if(id==RUN) start(WORK_RUN);
        if(id==REMOVE && selected(SAMPLE)>0 &&
           MessageBoxW(h,L"선택한 등록 이미지를 삭제할까요?",L"등록 이미지 삭제",0x124)==6) {
            const WCHAR *error=remove_sample(&state,selected(SAMPLE)-1);
            info(error?error:L"선택한 이미지를 삭제했습니다.");
            show_samples();
        }
        return 0;
    }
    case 0x0312:
        if(w==9) { request_stop(); stop_browser(); }
        return 0;
    case 0x8001:
        stop_set(&mode,0);
        InvalidateRect(picture,0,0); update_buttons();
        info(worker_error?worker_error:w==WORK_CAPTURE?L"미리보기에서 ‘다음’ 버튼을 드래그해 등록하세요.":
             w==WORK_TEST?L"버튼을 찾았습니다. 녹색 테두리로 위치를 확인하세요.":
             L"백그라운드 클릭을 요청했습니다. 대상 앱의 반응을 확인하세요.");
        return 0;
    case 0x0002:
        if(hotkey) UnregisterHotKey(h,9);
        stop_set(&cancel,1); stop_browser();
        PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(h,message,w,l);
}
void entry(void) {
    HANDLE user=GetModuleHandleW(L"user32.dll");
    int (*awareness)(HANDLE)=(int (*)(HANDLE))GetProcAddress(user,"SetProcessDpiAwarenessContext");
    if(!awareness || !awareness((HANDLE)(intptr_t)-4)) SetProcessDPIAware();
    unsigned (*system_dpi)(void)=(unsigned (*)(void))GetProcAddress(user,"GetDpiForSystem");
    if(system_dpi) { unsigned d=system_dpi(); if(d>=96 && d<=300) dpi=(int)d; }
    setup_store();
    instance=GetModuleHandleW(0);
    CLASS p={0}, c={0};
    p.size=sizeof(p); p.proc=paint_preview; p.instance=instance;
    p.cursor=LoadCursorW(0,(const WCHAR *)(intptr_t)32515); p.name=L"NC.Preview";
    c.size=sizeof(c); c.proc=window_proc; c.instance=instance; c.name=L"NC.Main";
    c.cursor=LoadCursorW(0,(const WCHAR *)(intptr_t)32512);
    c.icon=LoadIconW(0,(const WCHAR *)(intptr_t)32512);
    c.brush=(HANDLE)(intptr_t)16;
    if(!RegisterClassExW(&p) || !RegisterClassExW(&c)) ExitProcess(1);
    RECT rect={0,0,scale(1020),scale(690)};
    AdjustWindowRectEx(&rect,0x00cf0000,0,0);
    HWND window=CreateWindowExW(0,c.name,L"NextClick | 창 지정 자동 클릭",0x00cf0000,
        (int)0x80000000,(int)0x80000000,rect.right-rect.left,rect.bottom-rect.top,0,0,instance,0);
    if(!window) ExitProcess(2);
    ShowWindow(window,5); UpdateWindow(window);
    MSG msg; while(GetMessageW(&msg,0,0,0)>0) {
        if(msg.message==0x0100 && msg.wParam==27) request_stop();
        TranslateMessage(&msg); DispatchMessageW(&msg);
    }
    ExitProcess(0);
}
