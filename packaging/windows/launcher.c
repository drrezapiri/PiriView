/* Per-user GUI bootstrap. Never search PATH for the application interpreter. */
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static WCHAR root[32768], python[32768], command[32768], systemDir[32768];
static void fail(const WCHAR *message) {
    MessageBoxW(NULL, message, L"PiriView", MB_ICONERROR | MB_OK);
    ExitProcess(1);
}
void WINAPI start(void) {
    CreateMutexW(NULL, FALSE, L"Local\\PiriViewCommunityDesktop");
    DWORD n = GetModuleFileNameW(NULL, root, 32768);
    if (!n || n >= 32500) fail(L"Cannot resolve the installation directory.");
    while (n && root[n-1] != L'\\') --n;
    if (!n) fail(L"Invalid application path.");
    root[n-1] = 0;
    lstrcpyW(python,root);
    lstrcatW(python,L"\\runtime\\python.exe");
    lstrcpyW(command,L"\"");
    lstrcatW(command,python);
    lstrcatW(command,L"\" -I -B -X utf8 -m piriview.main");
    const WCHAR *clear[] = {L"PYTHONHOME",L"PYTHONPATH",L"VIRTUAL_ENV",L"CONDA_PREFIX",
        L"QT_PLUGIN_PATH",L"QT_QPA_PLATFORM_PLUGIN_PATH",L"QT_QPA_PLATFORM",L"QT_OPENGL",
        L"QML2_IMPORT_PATH", L"IMAGEIO_FFMPEG_EXE",NULL};
    for (int i=0; clear[i]; ++i) SetEnvironmentVariableW(clear[i],NULL);
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE",L"1");
    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE",L"1");
    if (GetSystemDirectoryW(systemDir,32768)) SetEnvironmentVariableW(L"PATH",systemDir);
    STARTUPINFOW si = {0};
    PROCESS_INFORMATION process;
    si.cb = sizeof(si);
    if (!CreateProcessW(python,command,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,root,&si,&process))
        fail(L"Cannot start the application-local Python runtime. Run PiriView Diagnostics or repair this installation.");
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess,INFINITE);
    DWORD code=1;
    GetExitCodeProcess(process.hProcess,&code);
    CloseHandle(process.hProcess);
    if (code) fail(L"PiriView stopped unexpectedly. Open PiriView Diagnostics from the Start menu and review the runtime checks.");
    ExitProcess(code);
}
