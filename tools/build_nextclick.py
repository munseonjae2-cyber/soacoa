from pebuild import binary, build, root

groups = {
    "kernel32.dll": """GetProcessHeap HeapAlloc HeapReAlloc HeapFree ExitProcess GetModuleHandleW
        GetCurrentProcessId OpenProcess CloseHandle QueryFullProcessImageNameW GetEnvironmentVariableW
        CreateDirectoryW CreateFileW ReadFile WriteFile DeleteFileW MoveFileW FindFirstFileW FindNextFileW
        FindClose MultiByteToWideChar WideCharToMultiByte CreateThread GetTickCount64 Sleep
        GetProcAddress CreateMutexW WaitForSingleObject ReleaseMutex""".split(),
    "user32.dll": """EnumWindows IsWindow IsWindowVisible IsWindowEnabled IsIconic
        GetWindowThreadProcessId GetClassNameW GetWindowTextW GetClientRect ClientToScreen ScreenToClient
        GetDC ReleaseDC PrintWindow ChildWindowFromPointEx GetAncestor PostMessageW SendMessageW
        SetProcessDPIAware RegisterClassExW CreateWindowExW DefWindowProcW ShowWindow UpdateWindow
        GetMessageW TranslateMessage DispatchMessageW PostQuitMessage SetWindowTextW EnableWindow
        MoveWindow BeginPaint EndPaint InvalidateRect FillRect DrawTextW LoadCursorW LoadIconW SetCapture
        ReleaseCapture MessageBoxW RegisterHotKey UnregisterHotKey AdjustWindowRectEx""".split(),
    "gdi32.dll": """CreateCompatibleDC DeleteDC DeleteObject GdiFlush SelectObject CreateDIBSection
        CreateSolidBrush CreatePen GetStockObject Rectangle SetBkMode StretchDIBits SetTextColor CreateFontW""".split(),
    "ole32.dll": ["CoCreateGuid","CoInitializeEx","CoUninitialize","CoCreateInstance"],
    "bcrypt.dll": ["BCryptGenRandom"],
    "shell32.dll": ["ShellExecuteW"],
    "ws2_32.dll": """WSAStartup WSACleanup socket accept bind listen getsockname recv send
        closesocket setsockopt ntohs inet_addr""".split(),
    "msvcrt.dll": ["memcpy","memset","memcmp","strcmp","strlen","strstr","strchr","_snprintf","_wcsicmp"],
}
project = root.parent
html = (project / "NextClick.html").read_bytes()
embedded = build / "embedded.c"
with embedded.open("w", encoding="ascii") as output:
    output.write("const unsigned char browser_html[] = {\n")
    for start in range(0, len(html), 24):
        output.write("    " + ",".join(str(value) for value in html[start:start + 24]) + ",\n")
    output.write("};\nconst unsigned browser_html_length = sizeof(browser_html);\n")

sources = [project / "src" / f"{name}.c" for name in ("desktop", "engine", "browser")]
binary([*sources, embedded], groups, project / "NextClick.exe")
