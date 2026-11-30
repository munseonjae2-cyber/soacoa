#ifndef NC_WIN_H
#define NC_WIN_H
#include <stdint.h>
#include <stddef.h>

typedef void *HANDLE;
typedef HANDLE HWND;
typedef HANDLE HDC;
typedef HANDLE HGDIOBJ;
typedef unsigned int UINT, DWORD;
typedef int BOOL;
typedef uint64_t WPARAM;
typedef int64_t LPARAM, LRESULT;
typedef wchar_t WCHAR;
typedef struct { int x,y; } POINT;
typedef struct { int left,top,right,bottom; } RECT;
typedef struct {
    HWND hwnd; UINT message; WPARAM wParam; LPARAM lParam; DWORD time; POINT pt; DWORD lPrivate;
} MSG;
typedef struct {
    HDC dc; BOOL erase; RECT rect; BOOL restore, inc_update; unsigned char reserved[32];
} PAINT;
typedef LRESULT (*WNDPROC)(HWND,UINT,WPARAM,LPARAM);
typedef struct {
    UINT size, style; WNDPROC proc; int cls_extra, wnd_extra; HANDLE instance, icon,cursor,brush;
    const WCHAR *menu,*name; HANDLE small_icon;
} CLASS;
typedef struct {
    DWORD size; int width,height; uint16_t planes,bits; DWORD compress,size_image;
    int x_ppm,y_ppm; DWORD used,important;
} BITMAPHEADER;
typedef struct {
    DWORD attr,create_lo,create_hi,access_lo,access_hi,write_lo,write_hi;
    DWORD size_hi,size_lo,res1,res2;
    WCHAR name[260],short_name[14];
} FILE_FIND;
typedef struct {
    uint32_t a; uint16_t b,c; uint8_t d[8];
} GUID;
typedef uint64_t SOCKET;
typedef unsigned short USHORT;

extern HANDLE GetProcessHeap(void);
extern void *HeapAlloc(HANDLE,DWORD,size_t);
extern void *HeapReAlloc(HANDLE,DWORD,void *,size_t);
extern BOOL HeapFree(HANDLE,DWORD,void *);
extern void ExitProcess(UINT) __attribute__((noreturn));
extern HANDLE GetModuleHandleW(const WCHAR *);
extern DWORD GetCurrentProcessId(void);
extern HANDLE OpenProcess(DWORD,BOOL,DWORD);
extern BOOL CloseHandle(HANDLE);
extern BOOL QueryFullProcessImageNameW(HANDLE,DWORD,WCHAR *,DWORD *);
extern DWORD GetEnvironmentVariableW(const WCHAR *,WCHAR *,DWORD);
extern BOOL CreateDirectoryW(const WCHAR *,void *);
extern HANDLE CreateFileW(const WCHAR *,DWORD,DWORD,void *,DWORD,DWORD,HANDLE);
extern BOOL ReadFile(HANDLE,void *,DWORD,DWORD *,void *);
extern BOOL WriteFile(HANDLE,const void *,DWORD,DWORD *,void *);
extern BOOL DeleteFileW(const WCHAR *);
extern BOOL MoveFileW(const WCHAR *,const WCHAR *);
extern HANDLE FindFirstFileW(const WCHAR *,FILE_FIND *);
extern BOOL FindNextFileW(HANDLE,FILE_FIND *);
extern BOOL FindClose(HANDLE);
extern int MultiByteToWideChar(UINT,DWORD,const char *,int,WCHAR *,int);
extern int WideCharToMultiByte(UINT,DWORD,const WCHAR *,int,char *,int,const char *,BOOL *);
extern HANDLE CreateThread(void *,size_t,DWORD (*)(void *),void *,DWORD,DWORD *);
extern uint64_t GetTickCount64(void);
extern void Sleep(DWORD);
extern HANDLE LoadLibraryW(const WCHAR *);
extern void *GetProcAddress(HANDLE,const char *);
extern HANDLE CreateMutexW(void *,BOOL,const WCHAR *);
extern DWORD WaitForSingleObject(HANDLE,DWORD);
extern BOOL ReleaseMutex(HANDLE);

extern BOOL EnumWindows(BOOL (*)(HWND,LPARAM),LPARAM);
extern BOOL IsWindow(HWND), IsWindowVisible(HWND), IsWindowEnabled(HWND), IsIconic(HWND);
extern DWORD GetWindowThreadProcessId(HWND,DWORD *);
extern int GetClassNameW(HWND,WCHAR *,int), GetWindowTextW(HWND,WCHAR *,int);
extern BOOL GetClientRect(HWND,RECT *), ClientToScreen(HWND,POINT *), ScreenToClient(HWND,POINT *);
extern HDC GetDC(HWND);
extern int ReleaseDC(HWND,HDC);
extern BOOL PrintWindow(HWND,HDC,UINT);
extern HWND ChildWindowFromPointEx(HWND,POINT,UINT), GetAncestor(HWND,UINT);
extern BOOL PostMessageW(HWND,UINT,WPARAM,LPARAM);
extern LRESULT SendMessageW(HWND,UINT,WPARAM,LPARAM);
extern BOOL SetProcessDPIAware(void);
extern unsigned short RegisterClassExW(const CLASS *);
extern HWND CreateWindowExW(DWORD,const WCHAR *,const WCHAR *,DWORD,int,int,int,int,HWND,HANDLE,HANDLE,void *);
extern LRESULT DefWindowProcW(HWND,UINT,WPARAM,LPARAM);
extern BOOL ShowWindow(HWND,int), UpdateWindow(HWND);
extern BOOL GetMessageW(MSG *,HWND,UINT,UINT), TranslateMessage(const MSG *);
extern LRESULT DispatchMessageW(const MSG *);
extern void PostQuitMessage(int);
extern BOOL SetWindowTextW(HWND,const WCHAR *), EnableWindow(HWND,BOOL), DestroyWindow(HWND);
extern BOOL MoveWindow(HWND,int,int,int,int,BOOL);
extern HDC BeginPaint(HWND,PAINT *);
extern BOOL EndPaint(HWND,const PAINT *), InvalidateRect(HWND,const RECT *,BOOL);
extern int FillRect(HDC,const RECT *,HANDLE), DrawTextW(HDC,const WCHAR *,int,RECT *,UINT);
extern HANDLE LoadCursorW(HANDLE,const WCHAR *), LoadIconW(HANDLE,const WCHAR *);
extern HWND SetCapture(HWND);
extern BOOL ReleaseCapture(void);
extern int MessageBoxW(HWND,const WCHAR *,const WCHAR *,UINT);
extern BOOL RegisterHotKey(HWND,int,UINT,UINT), UnregisterHotKey(HWND,int);
extern BOOL AdjustWindowRectEx(RECT *,DWORD,BOOL,DWORD);
extern void *ShellExecuteW(HWND,const WCHAR *,const WCHAR *,const WCHAR *,const WCHAR *,int);

extern HDC CreateCompatibleDC(HDC);
extern BOOL DeleteDC(HDC), DeleteObject(HGDIOBJ), GdiFlush(void);
extern HGDIOBJ SelectObject(HDC,HGDIOBJ), CreateDIBSection(HDC,const BITMAPHEADER *,UINT,void **,HANDLE,DWORD);
extern HGDIOBJ CreateSolidBrush(DWORD), CreatePen(int,int,DWORD), GetStockObject(int);
extern BOOL Rectangle(HDC,int,int,int,int);
extern int SetBkMode(HDC,int), StretchDIBits(HDC,int,int,int,int,int,int,int,int,const void *,const BITMAPHEADER *,UINT,DWORD);
extern DWORD SetTextColor(HDC,DWORD);
extern HANDLE CreateFontW(int,int,int,int,int,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,DWORD,const WCHAR *);
extern int CoCreateGuid(GUID *);
extern int CoInitializeEx(void *,DWORD);
extern void CoUninitialize(void);
extern int CoCreateInstance(const GUID *,void *,DWORD,const GUID *,void **);
extern int BCryptGenRandom(HANDLE,void *,DWORD,DWORD);

extern int WSAStartup(USHORT,void *), WSACleanup(void);
extern SOCKET socket(int,int,int), accept(SOCKET,void *,int *);
extern int bind(SOCKET,const void *,int), listen(SOCKET,int), getsockname(SOCKET,void *,int *);
extern int recv(SOCKET,char *,int,int), send(SOCKET,const char *,int,int);
extern int closesocket(SOCKET), setsockopt(SOCKET,int,int,const char *,int);
extern USHORT htons(USHORT), ntohs(USHORT);
extern unsigned int inet_addr(const char *);

extern void *memcpy(void *,const void *,size_t), *memset(void *,int,size_t), *memmove(void *,const void *,size_t);
extern int memcmp(const void *,const void *,size_t), strcmp(const char *,const char *), strncmp(const char *,const char *,size_t);
extern size_t strlen(const char *);
extern char *strstr(const char *,const char *), *strchr(const char *,int);
extern int _snprintf(char *,size_t,const char *,...);
extern int _wcsicmp(const WCHAR *,const WCHAR *);

#define ARR(a) ((unsigned)(sizeof(a)/sizeof(*(a))))
#define BAD_HANDLE ((HANDLE)(int64_t)-1)
#define BAD_SOCKET ((SOCKET)-1)
#define RGB(r,g,b) ((DWORD)(r)|((DWORD)(g)<<8)|((DWORD)(b)<<16))
#endif
