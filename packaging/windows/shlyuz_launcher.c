/*
 * Шлюз (shlyuz) — Native Win64 GUI Launcher (.exe)
 * Cross-compiled with x86_64-w64-mingw32-gcc -O2 -mwindows -municode
 *
 * Locates app\window.py relative to this executable and launches it via
 * embedded/system pythonw.exe without flashing a console window.
 */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>

static int try_launch(const wchar_t *exe, const wchar_t *script_path, const wchar_t *work_dir) {
    wchar_t cmd[2048];
    swprintf(cmd, 2048, L"\"%ls\" \"%ls\"", exe, script_path);

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;

    if (CreateProcessW(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, work_dir, &si, &pi)) {
        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
        return 1;
    }
    return 0;
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR lpCmdLine, int nShow) {
    (void)hInst; (void)hPrev; (void)lpCmdLine; (void)nShow;

    wchar_t exe_path[MAX_PATH];
    if (!GetModuleFileNameW(NULL, exe_path, MAX_PATH)) {
        return 1;
    }

    wchar_t *slash = wcsrchr(exe_path, L'\\');
    if (slash) *slash = L'\0';

    wchar_t script_path[MAX_PATH];
    swprintf(script_path, MAX_PATH, L"%ls\\app\\window.py", exe_path);

    if (GetFileAttributesW(script_path) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(
            NULL,
            L"Не найден app\\window.py рядом с shlyuz.exe.\nРаспакуйте архив целиком и запустите shlyuz.exe снова.",
            L"Шлюз (Shlyuz)",
            MB_OK | MB_ICONERROR
        );
        return 1;
    }

    wchar_t embedded_py[MAX_PATH];
    swprintf(embedded_py, MAX_PATH, L"%ls\\python\\pythonw.exe", exe_path);

    const wchar_t *candidates[] = {
        embedded_py,
        L"pythonw.exe",
        L"pyw.exe",
        L"python.exe",
        L"py.exe"
    };

    for (int i = 0; i < 5; i++) {
        if (try_launch(candidates[i], script_path, exe_path)) {
            return 0;
        }
    }

    MessageBoxW(
        NULL,
        L"Python 3 не найден в системе.\nУстановите Python 3.10+ (python.org) или скачайте автономный shlyuz-windows-x64.exe из GitHub Releases.",
        L"Шлюз (Shlyuz)",
        MB_OK | MB_ICONWARNING
    );
    return 1;
}
