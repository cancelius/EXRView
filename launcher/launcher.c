// EXR View launcher: starts venv\Scripts\pythonw.exe exrview.py <args> from the exe's folder.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <wchar.h>

static const wchar_t *skip_arg0(const wchar_t *cmd) {
    if (*cmd == L'"') { cmd++; while (*cmd && *cmd != L'"') cmd++; if (*cmd) cmd++; }
    else { while (*cmd && *cmd != L' ' && *cmd != L'\t') cmd++; }
    while (*cmd == L' ' || *cmd == L'\t') cmd++;
    return cmd;
}

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, LPWSTR lp, int show) {
    wchar_t dir[MAX_PATH * 2], py[MAX_PATH * 2], script[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH * 2);
    if (!n) return 1;
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    swprintf(py, MAX_PATH * 2, L"%ls\\venv\\Scripts\\pythonw.exe", dir);
    swprintf(script, MAX_PATH * 2, L"%ls\\exrview.py", dir);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"Python environment (venv) not found.\nPlease run install.bat in this folder first.",
                    L"EXR View", MB_ICONWARNING);
        return 1;
    }
    const wchar_t *args = skip_arg0(GetCommandLineW());
    size_t len = wcslen(py) + wcslen(script) + wcslen(args) + 16;
    wchar_t *cmd = (wchar_t *)HeapAlloc(GetProcessHeap(), 0, len * sizeof(wchar_t));
    swprintf(cmd, len, L"\"%ls\" \"%ls\" %ls", py, script, args);
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        MessageBoxW(NULL, L"Could not start Python.", L"EXR View", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
