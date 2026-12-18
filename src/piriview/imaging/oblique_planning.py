"""Pure physical geometry for a perpendicular oblique planning triad."""
import math
import numpy as np
from piriview.imaging.oblique import build_stack
from piriview.imaging.transforms import RigidTransform


def source_basis(geometry):
    x = np.asarray(geometry.column_step)/geometry.spacing[2]
    y = np.asarray(geometry.row_step)/geometry.spacing[1]
    basis = np.column_stack((x, y, np.cross(x, y)))
    basis.flags.writeable = False
    return basis


def triad_axes(basis, stored=None):
    x, y, z = basis.T
    if stored is not None:
        u, v, n = map(np.asarray, (stored.column, stored.row, stored.normal))
        if stored.base_axis == 0:
            x, y, z = u, v, n
        elif stored.base_axis == 1:
            x, y, z = u, n, -v
        else:
            x, y, z = -n, u, -v
    return ((x, y), (x, -z), (y, -z))


def bounded_index(stack, point):
    value = (np.dot(np.asarray(point)-stack.anchor, stack.normal)-stack.first_mm)/stack.step_mm
    return min(stack.count-1, max(0, int(math.ceil(float(value)-.5-1e-7))))


def through_point(dataset, stack, point):
    normal = np.asarray(stack.normal)
    anchor = np.asarray(stack.anchor) + normal*np.dot(np.asarray(point)-stack.anchor, normal)
    return build_stack(dataset, anchor, stack.column, stack.row, step_mm=stack.step_mm, base_axis=stack.base_axis)


def stepped_point(stack, start_index, end_index, point):
    return tuple(np.asarray(point) + np.asarray(stack.normal)*(end_index-start_index)*stack.step_mm)


def triad_angles(stacks, basis):
    # Normals determine the triad; each screen may have independent in-plane roll.
    normals = [np.asarray(stack.normal) for stack in stacks]
    matrix = np.column_stack((-normals[2], normals[1], normals[0])) @ basis.T
    y = math.asin(float(np.clip(-matrix[2, 0], -1, 1)))
    if abs(math.cos(y)) > 1e-6:
        x, z = math.atan2(matrix[2, 1], matrix[2, 2]), math.atan2(matrix[1, 0], matrix[0, 0])
    else:
        x, z = math.atan2(-matrix[1, 2], matrix[1, 1]), 0.
    return tuple(math.degrees(v) for v in (x, y, z))


def axes_at_angles(basis, angles):
    rotation = np.asarray(RigidTransform.from_controls((0, 0, 0), tuple(angles), (0, 0, 0)).rotation).reshape(3, 3)
    return triad_axes(rotation @ basis)


def drag_axes(stacks, cell_id, plane, pivot, start_pixel, end_pixel):
    a = np.asarray(plane.patient_point(*start_pixel))-pivot
    b = np.asarray(plane.patient_point(*end_pixel))-pivot
    axis = np.asarray(stacks[cell_id].normal)
    a -= axis*np.dot(a, axis)
    b -= axis*np.dot(b, axis)
    if min(np.linalg.norm(a), np.linalg.norm(b)) < .1:
        return None
    angle = math.atan2(float(np.dot(axis, np.cross(a, b))), float(np.dot(a, b)))
    # Rodrigues rotation; the hovered screen stays fixed while its lines turn.
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    rotation = np.eye(3) + math.sin(angle)*k + (1-math.cos(angle))*(k@k)
    return tuple((stack.column, stack.row) if i == cell_id else (rotation@stack.column, rotation@stack.row)
                 for i, stack in enumerate(stacks))


def mapped_stack(dataset, stack, centre, mapping):
    rotation = np.asarray(mapping.rotation).reshape(3, 3)
    return build_stack(dataset, mapping.point(centre), rotation@stack.column, rotation@stack.row,
                       step_mm=stack.step_mm, base_axis=stack.base_axis)
