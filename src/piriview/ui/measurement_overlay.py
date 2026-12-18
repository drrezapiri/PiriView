"""Screen-only labels, drawing and hit tests use the shared canvas transform."""
from math import atan2, degrees, ceil
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPainterPath, QFontMetricsF
from piriview.preferences.models import MeasurementAppearance

TEXT_FLAGS = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap


def draw_cursor_value(painter, canvas, value):
    point, text = value
    position = canvas.image_to_widget(*point)+QPointF(14, 18)
    bounds = canvas.image_rect().intersected(QRectF(canvas.contentsRect())).adjusted(2, 2, -2, -2)
    metrics = QFontMetricsF(canvas.font())
    width = min(320., bounds.width())
    box = metrics.boundingRect(QRectF(0, 0, max(1., width-12), 1000), int(TEXT_FLAGS), text).adjusted(-6, -4, 6, 4)
    box.setHeight(min(box.height(), bounds.height()))
    box.moveTopLeft(QPointF(max(bounds.left(), min(position.x(), bounds.right()-box.width())),
                           max(bounds.top(), min(position.y(), bounds.bottom()-box.height()))))
    painter.save()
    painter.setClipRect(QRectF(canvas.contentsRect()))
    painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
    painter.fillRect(box, QColor(15, 23, 32, 225))
    painter.setPen(QColor("#f4f7fb"))
    painter.drawText(box.adjusted(6, 4, -6, -4), TEXT_FLAGS, text)
    painter.restore()


def screen_geometry(canvas, item):
    start, end = canvas.image_to_widget(*item.start), canvas.image_to_widget(*item.end)
    if not item.text:
        return start, end, QRectF()
    metrics = QFontMetricsF(canvas.font())
    bounds = canvas.image_rect().intersected(QRectF(canvas.contentsRect())).adjusted(3, 3, -3, -3)
    width = min(228, max(12, bounds.width()), max(ceil(metrics.horizontalAdvance(line))+12 for line in item.text.splitlines()))
    size = metrics.boundingRect(QRectF(0, 0, max(1, width-8), 10000), int(TEXT_FLAGS), item.text)
    height = min(size.height()+6, max(1, bounds.height()))
    if item.label_position is not None:
        position = canvas.image_to_widget(*item.label_position)
    elif item.kind == "text":
        position = start
    elif item.kind != "distance" and item.outline:
        path, _ = shape_path(canvas, item)
        position = path.boundingRect().topRight()+QPointF(8, 0)
    else:
        position = (start+end)/2+QPointF(8, 8)
    x = max(bounds.left(), min(position.x(), bounds.right()-width))
    y = max(bounds.top(), min(position.y(), bounds.bottom()-height))
    return start, end, QRectF(x, y, width, height)


def halo(color):
    # Keep very dark user-selected colors visible on a black canvas too.
    return QColor("#f2f5f8" if color.lightnessF() < .35 else "#101820")


def shape_path(canvas, item):
    points = [canvas.image_to_widget(*p) for p in item.outline] if item.outline else [canvas.image_to_widget(*item.start), canvas.image_to_widget(*item.end)]
    path = QPainterPath(points[0])
    for point in points[1:]:
        path.lineTo(point)
    if item.kind not in ("distance", "arrow", "text") and len(points) > 2:
        path.closeSubpath()
    if item.kind == "arrow":
        start, end = points
        delta = end-start
        length = (delta.x()**2+delta.y()**2)**.5
        if length > 0:
            direction = delta/length
            normal = QPointF(-direction.y(), direction.x())
            size = min(12., length*.4)
            path.moveTo(end-direction*size+normal*size*.5)
            path.lineTo(end)
            path.lineTo(end-direction*size-normal*size*.5)
    path.setFillRule(Qt.FillRule.WindingFill)
    for contour in item.extra_outlines:
        part = [canvas.image_to_widget(*p) for p in contour]
        path.moveTo(part[0])
        for point in part[1:]:
            path.lineTo(point)
        path.closeSubpath()
    return path, points


def handle_points(canvas, item):
    if not item.editable_handles:
        return []
    points = item.handles or (item.start, item.end)
    # Dense freehand outlines remain movable by their boundary; selected control
    # handles are spaced out so every boundary pixel is not an edit handle.
    step = max(1, (len(points)+63)//64)
    return [(i, canvas.image_to_widget(*points[i])) for i in range(0, len(points), step)]


def draw_distances(painter, canvas):
    style = getattr(canvas, "measurement_appearance", MeasurementAppearance())
    painter.setFont(canvas.font())
    for item in canvas.measurement_overlays:
        start, end, label = screen_geometry(canvas, item)
        color = QColor(style.selected_color if item.selected else style.color)
        path, _ = shape_path(canvas, item)
        if item.kind not in ("distance", "arrow", "text") and style.fill_opacity:
            fill = QColor(color)
            fill.setAlphaF(style.fill_opacity)
            painter.fillPath(path, fill)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(halo(color), 4))
        painter.drawPath(path)
        for first, second, title in item.dimensions:
            a, b = canvas.image_to_widget(*first), canvas.image_to_widget(*second)
            painter.setPen(QPen(halo(color), 3))
            painter.drawLine(a, b)
            painter.setPen(QPen(color, 1., Qt.PenStyle.DashLine))
            painter.drawLine(a, b)
            marker = a+(b-a)*.85+QPointF(4, -4)
            painter.setPen(halo(color))
            painter.drawText(marker+QPointF(1, 1), title)
            painter.setPen(color)
            painter.drawText(marker, title)
        painter.setPen(QPen(color, 1.8, Qt.PenStyle.DashLine if item.draft else Qt.PenStyle.SolidLine))
        painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for _, point in handle_points(canvas, item) if item.selected or item.kind == "distance" else ():
            if item.selected:
                painter.setBrush(halo(color))
                painter.drawEllipse(point, 4, 4)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                painter.drawEllipse(point, 2, 2)
        if label.isEmpty():
            continue
        if item.kind != "text" and (item.label_position is not None or item.kind not in ("distance", "arrow")):
            midpoint = (start+end)/2
            edge = QPointF(max(label.left(), min(midpoint.x(), label.right())),
                           max(label.top(), min(midpoint.y(), label.bottom())))
            painter.setPen(QPen(color, 1., Qt.PenStyle.DotLine))
            painter.drawLine(midpoint, edge)
        if item.selected or item.kind == "text":
            painter.setPen(QPen(color, 1.))
            painter.drawRoundedRect(label, 2, 2)
        text_rect = label.adjusted(4, 3, -4, -3)
        text_color = QColor(style.text_color)
        painter.save()
        painter.setClipRect(QRectF(canvas.contentsRect()))
        painter.setClipRect(label, Qt.ClipOperation.IntersectClip)
        painter.setPen(halo(text_color))
        for x, y in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            painter.drawText(text_rect.translated(x, y), TEXT_FLAGS, item.text)
        painter.setPen(text_color)
        painter.drawText(text_rect, TEXT_FLAGS, item.text)
        painter.restore()


def measurement_hit(canvas, point):
    if not canvas.image_rect().intersected(QRectF(canvas.contentsRect())).contains(point):
        return None, None, None
    items = sorted(canvas.measurement_overlays, key=lambda a: a.selected, reverse=True)
    for item in items:
        if item.draft:
            continue
        start, end, label = screen_geometry(canvas, item)
        for index, endpoint in handle_points(canvas, item) if item.selected or item.kind == "distance" else ():
            if (point-endpoint).manhattanLength() <= 10:
                return item.annotation_id, "body" if index == 0 and item.kind in ("circle", "ellipse") else index, None
        if label.contains(point):
            return item.annotation_id, "body" if item.kind == "text" else "label", canvas.widget_to_image(label.topLeft(),unbounded=True)
        if item.kind == "text":
            continue
        path, points = shape_path(canvas, item)
        if item.kind not in ("distance", "arrow") and path.contains(point):
            return item.annotation_id, "body", None
        if item.kind not in ("distance", "arrow"):
            points.append(points[0])
        segments = list(zip(points, points[1:]))
        for contour in item.extra_outlines:
            part = [canvas.image_to_widget(*p) for p in contour]
            segments.extend(zip(part, (*part[1:], part[0])))
        for first, second in segments:
            delta = second-first
            squared = QPointF.dotProduct(delta, delta)
            ratio = max(0., min(1., QPointF.dotProduct(point-first, delta)/squared)) if squared > 0 else 0
            if (point-(first+ratio*delta)).manhattanLength() <= 8:
                return item.annotation_id, "body", None
    return None, None, None


def hit_cursor(canvas, hit, editable=True, dragging=False):
    if hit[0] is None:
        return None
    if hit[1] == "label":
        return Qt.CursorShape.ClosedHandCursor if dragging else Qt.CursorShape.OpenHandCursor
    if not editable:
        return Qt.CursorShape.ForbiddenCursor
    if hit[1] == "body":
        return Qt.CursorShape.SizeAllCursor
    item = next((item for item in canvas.measurement_overlays if item.annotation_id == hit[0]), None)
    if item is not None:
        if item.kind in ("polygon", "freehand", "magnetic", "smart"):
            return Qt.CursorShape.CrossCursor
        start, end, _ = screen_geometry(canvas, item)
        angle = degrees(atan2(end.y()-start.y(), end.x()-start.x())) % 180
        return (Qt.CursorShape.SizeHorCursor if angle < 22.5 or angle >= 157.5 else
                Qt.CursorShape.SizeFDiagCursor if angle < 67.5 else
                Qt.CursorShape.SizeVerCursor if angle < 112.5 else Qt.CursorShape.SizeBDiagCursor)
    return None
