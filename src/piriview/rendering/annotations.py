"""Anatomical edge text from the actual displayed LPS plane, never a plane name."""
import math


def edge_labels(geometry, rotation_deg=0.) -> tuple[str, str, str, str]:
    if geometry is None:
        return ("", "", "", "")

    def direction(vector):
        length = math.sqrt(sum(v * v for v in vector))
        if not math.isfinite(length) or length == 0:
            return ""
        return "".join(("LPS"[i] if vector[i] > 0 else "RAI"[i])
                       for i in sorted(range(3), key=lambda i: -abs(vector[i]))
                       if abs(vector[i]) / length > .001)

    row, col = geometry.row_step, geometry.column_step
    if rotation_deg:
        rnorm=math.sqrt(sum(v*v for v in row)); cnorm=math.sqrt(sum(v*v for v in col))
        a=math.radians(rotation_deg); c,s=math.cos(a),math.sin(a)
        row,col=(tuple(s*x/cnorm+c*y/rnorm for x,y in zip(col,row)),
                 tuple(c*x/cnorm-s*y/rnorm for x,y in zip(col,row)))
    return (direction(tuple(-v for v in col)), direction(col),
            direction(tuple(-v for v in row)), direction(row))
