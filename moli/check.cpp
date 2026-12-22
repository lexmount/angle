// Verify the complete archive can be linked outside GN with system libraries.
// EGL's client extensions do not require a GPU or a current context.
#define EGLAPI
#include <EGL/egl.h>
#include <cstdio>
#include <cstring>

int main()
{
    const char *extensions = eglQueryString(EGL_NO_DISPLAY, EGL_EXTENSIONS);
    if (!extensions)
        return 1;
    std::puts(extensions);
#ifdef _WIN32
    if (!std::strstr(extensions, "EGL_ANGLE_platform_angle_d3d "))
        return 1;
#elif defined(__APPLE__)
    if (!std::strstr(extensions, "EGL_ANGLE_platform_angle_metal "))
        return 1;
#endif
    return !std::strstr(extensions, "EGL_ANGLE_platform_angle_vulkan ") ||
           !std::strstr(extensions, "EGL_ANGLE_platform_angle_device_type_swiftshader ");
}
