"""Rigid point/plane mappings in millimetres; never rewrite source geometry."""

from dataclasses import dataclass
import numpy as np

from piriview.imaging.geometry import PlaneGeometry


@dataclass(frozen=True)
class RigidTransform:
    # Forward mapping: moving/source patient point -> fixed/target patient point.
    rotation: tuple[float, ...] = (1., 0., 0., 0., 1., 0., 0., 0., 1.)
    translation: tuple[float, float, float] = (0., 0., 0.)

    def __post_init__(self):
        r, t = np.asarray(self.rotation, dtype=float), np.asarray(self.translation, dtype=float)
        if r.shape != (9,) or t.shape != (3,) or not np.isfinite(r).all() or not np.isfinite(t).all():
            raise ValueError("Rigid transform needs finite rotation and translation")
        r = r.reshape(3, 3)
        if not np.allclose(r.T @ r, np.eye(3), atol=1e-7, rtol=0) or not np.isclose(np.linalg.det(r), 1, atol=1e-7):
            raise ValueError("Alignment must be rigid: no scaling, shear or reflection")
        object.__setattr__(self, "rotation", tuple(float(v) for v in r.flat))
        object.__setattr__(self, "translation", tuple(float(v) for v in t))

    @classmethod
    def from_controls(cls, translation=(0., 0., 0.), angles=(0., 0., 0.), centre=(0., 0., 0.)):
        """Extrinsic patient X, Y, Z rotations, then translation; degrees/mm."""
        x, y, z = np.deg2rad(angles)
        cx, cy, cz, sx, sy, sz = np.cos(x), np.cos(y), np.cos(z), np.sin(x), np.sin(y), np.sin(z)
        rx = np.array(((1, 0, 0), (0, cx, -sx), (0, sx, cx)))
        ry = np.array(((cy, 0, sy), (0, 1, 0), (-sy, 0, cy)))
        rz = np.array(((cz, -sz, 0), (sz, cz, 0), (0, 0, 1)))
        r = rz @ ry @ rx
        t = np.asarray(centre) + translation - r @ centre
        return cls(tuple(r.flat), tuple(t))

    @property
    def is_identity(self):
        return np.allclose(self.rotation, RigidTransform().rotation, atol=1e-10, rtol=0) and np.allclose(self.translation, 0, atol=1e-10, rtol=0)

    def points(self, points):
        return np.asarray(points) @ np.asarray(self.rotation).reshape(3, 3).T + self.translation

    def point(self, point):
        return tuple(float(v) for v in self.points(point))

    def inverse(self):
        r = np.asarray(self.rotation).reshape(3, 3).T
        return RigidTransform(tuple(r.flat), tuple(-r @ self.translation))

    def then(self, following):
        r = np.asarray(following.rotation).reshape(3, 3) @ np.asarray(self.rotation).reshape(3, 3)
        return RigidTransform(tuple(r.flat), following.point(self.translation))

    def plane(self, plane: PlaneGeometry) -> PlaneGeometry:
        r = np.asarray(self.rotation).reshape(3, 3)
        return PlaneGeometry(self.point(plane.origin), tuple(r @ plane.row_step), tuple(r @ plane.column_step))
