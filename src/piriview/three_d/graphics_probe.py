"""Desktop OpenGL preflight used in the Windows renderer child, before VTK.

VTK's Windows factory can exit natively while probing unsupported WGL/OSMesa.
Qt can report the actual context version without entering that factory.
"""


def desktop_context():
    from PySide6.QtGui import QOpenGLContext, QOffscreenSurface, QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    requested = QSurfaceFormat()
    requested.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    requested.setVersion(3, 2)
    context = QOpenGLContext()
    context.setFormat(requested)
    if not context.create() or not context.isValid():
        return app, "Desktop OpenGL 3.2 could not be created. Check graphics-driver and remote-desktop support."
    actual = context.format()
    version = (actual.majorVersion(), actual.minorVersion())
    if context.isOpenGLES() or version < (3, 2):
        return app, f"Desktop OpenGL 3.2 is required; this context provides {version[0]}.{version[1]}."
    surface = QOffscreenSurface()
    surface.setFormat(actual)
    surface.create()
    try:
        if not surface.isValid() or not context.makeCurrent(surface):
            return app, "The desktop graphics context cannot be made current. Check the display driver."
    finally:
        context.doneCurrent()
        surface.destroy()
    # Keep QApplication alive for the subsequent VTK/Qt child window.
    return app, None
