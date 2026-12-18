"""One vascular annotation owner, with explicit baseline and shared annotation history."""
from dataclasses import replace
from math import dist
from uuid import uuid4
from .models import VascularAnnotations, VesselPath, PathSource, point, MAX_POINTS
from .views import OrthogonalView, MARKER_COLORS


class VascularService:
    def __init__(self):
        self.annotations = VascularAnnotations()
        self.saved = self.annotations
        self.selected_id = None
        self.selected_point = None
        self.selected_orthogonal_id = None
        self.draft = None  # (identity, name, source, ordered physical points)
        self.editing = None
        self._edit_deformation = None
        self._edit_selection = None
        self.revision = 0
        self._undo, self._redo = [], []
        self.history = None

    @property
    def dirty(self):
        return self.annotations != self.saved or self.draft is not None or bool(self.history and self.history.dirty())

    @property
    def change_token(self):
        return self.revision, self.draft

    @property
    def can_undo(self):
        return self.history.measurements.can_undo if self.history else bool(self._undo)

    @property
    def can_redo(self):
        return self.history.measurements.can_redo if self.history else bool(self._redo)

    def restore(self, annotations=None, *, saved=None):
        if annotations is not None and not isinstance(annotations, VascularAnnotations):
            raise ValueError('Invalid vascular annotations')
        annotations = annotations or VascularAnnotations()
        if saved is not None and (not isinstance(saved, VascularAnnotations) or saved.case_id != annotations.case_id):
            raise ValueError("Saved vascular baseline belongs to another case")
        paths={p.path_id:p for p in annotations.paths}
        valid=lambda v:v.path_id in paths and v.source_id==paths[v.path_id].source.image_id
        from .cpr import arc_length_mm
        lengths={}
        saved_views=[]
        for v in annotations.orthogonals:
            if not valid(v):continue
            if v.path_id not in lengths:lengths[v.path_id]=arc_length_mm(paths[v.path_id])
            saved_views.append(replace(v,position_mm=min(v.position_mm,lengths[v.path_id])))
        saved_views=tuple(saved_views)
        assigned=set()
        views=[]
        for view in annotations.views:
            if not valid(view):continue
            if view.kind=='orthogonal':
                saved_view=next((o for o in saved_views if o.view_id==view.orthogonal_id),None)
                if saved_view is None or saved_view.path_id!=view.path_id or saved_view.source_id!=view.source_id:continue
                if saved_view.view_id in assigned:continue
                assigned.add(saved_view.view_id)
                view=replace(saved_view.for_cell(view.cell_id),show_pathline=view.show_pathline,recalled_measurement_id=view.recalled_measurement_id)
            views.append(view)
        annotations=replace(annotations,views=tuple(views),orthogonals=saved_views)
        self.selected_orthogonal_id=saved_views[0].view_id if saved_views else None
        self.annotations = annotations
        self.saved = self.annotations if saved is None else saved
        self.draft = None
        self.editing = None
        self._edit_deformation = self._edit_selection = None
        self.selected_id = None
        self.selected_point = None
        self._undo.clear(); self._redo.clear()
        self.revision += 1

    def mark_saved(self, annotations=None):
        snapshot = self.annotations if annotations is None else annotations
        if snapshot.case_id == self.annotations.case_id:
            self.saved = snapshot
            if self.history:self.history.measurements.mark_saved()

    def get(self, path_id=None):
        return next((p for p in self.annotations.paths if p.path_id == (path_id or self.selected_id)), None)

    def select(self, path_id):
        if path_id is not None and self.get(path_id) is None:
            raise ValueError('Vessel path no longer exists')
        self.selected_id, self.selected_point = path_id, None

    def select_point(self, index):
        item = self.get()
        if item is None or type(index) is not int or not 0 <= index < len(item.points):
            raise ValueError('Select a valid control point')
        self.selected_point = index

    def _commit(self, paths, views=None, orthogonals=None):
        if self.history and self.history.measurements._history_before is None:
            return self.history.execute(lambda:self._commit(paths, views, orthogonals))
        identities={p.path_id for p in paths}
        views=self.annotations.views if views is None else views
        orthogonals=self.annotations.orthogonals if orthogonals is None else orthogonals
        orthogonals=tuple(o for o in orthogonals if o.path_id in identities)
        saved={o.view_id:o for o in orthogonals}
        resolved=[]
        for v in views:
            if v.path_id not in identities:continue
            if v.kind=='orthogonal':
                o=saved.get(v.orthogonal_id)
                if o is None:continue
                v=replace(o.for_cell(v.cell_id),show_pathline=v.show_pathline,recalled_measurement_id=v.recalled_measurement_id)
            resolved.append(v)
        collection = replace(self.annotations,paths=tuple(paths),views=tuple(resolved),orthogonals=orthogonals)
        if collection != self.annotations:
            if self.editing is None and self.history is None:
                self._undo.append(self.annotations); self._undo = self._undo[-100:]
            if self.history is None and self.editing is None:self._redo.clear()
            self.annotations = collection
            self.revision += 1

    def orthogonal(self, identity=None):
        identity=self.selected_orthogonal_id if identity is None else identity
        return next((o for o in self.annotations.orthogonals if o.view_id==identity),None)

    def select_orthogonal(self,identity):
        if identity is not None and self.orthogonal(identity) is None:raise ValueError('Saved view no longer exists')
        self.selected_orthogonal_id=identity

    def new_orthogonal(self,path_id=None,position_mm=None):
        from .cpr import arc_length_mm
        path=self.get(path_id)
        if path is None:raise ValueError('Select a completed vessel path')
        if len(self.annotations.orthogonals)>=1024:raise ValueError('Saved view limit reached')
        active=self.orthogonal()
        if position_mm is None:
            position_mm=active.position_mm if active and active.path_id==path.path_id else arc_length_mm(path)/2
        existing={o.name for o in self.annotations.orthogonals if o.path_id==path.path_id}
        number=1
        while f'Orthogonal {number}' in existing:number+=1
        saved=OrthogonalView(uuid4().hex,f'Orthogonal {number}',path.path_id,path.source.image_id,
            position_mm=position_mm,marker_color=MARKER_COLORS[(number-1)%len(MARKER_COLORS)])
        self._commit(self.annotations.paths,orthogonals=(*self.annotations.orthogonals,saved))
        self.selected_orthogonal_id=saved.view_id
        return saved

    def put_orthogonal(self,saved):
        path=self.get(saved.path_id)
        if path is None or path.source.image_id!=saved.source_id:raise ValueError('Invalid saved view source')
        from .cpr import arc_length_mm
        saved=replace(saved,position_mm=min(saved.position_mm,arc_length_mm(path)))
        existing=self.orthogonal(saved.view_id)
        values=tuple(saved if o.view_id==saved.view_id else o for o in self.annotations.orthogonals)
        views=self.annotations.views
        if existing and abs(saved.position_mm-existing.position_mm)>1e-6:
            views=tuple(replace(v,recalled_measurement_id=None) if v.orthogonal_id==saved.view_id else v for v in views)
        self._commit(self.annotations.paths,views,values if existing else (*values,saved))

    def delete_orthogonal(self,identity):
        self._commit(self.annotations.paths,orthogonals=tuple(o for o in self.annotations.orthogonals if o.view_id!=identity))
        if self.selected_orthogonal_id==identity:self.selected_orthogonal_id=None

    def view(self, cell_id):
        return next((v for v in self.annotations.views if v.cell_id==cell_id),None)

    def assign_view(self,view):
        path=self.get(view.path_id)
        if path is None or path.source.image_id!=view.source_id:
            raise ValueError('Vascular view requires its original vessel path and source')
        orthogonals=self.annotations.orthogonals
        if view.kind=='orthogonal':
            saved=self.orthogonal(view.orthogonal_id) if view.orthogonal_id else None
            if view.orthogonal_id and (saved is None or saved.path_id!=view.path_id or saved.source_id!=view.source_id):
                raise ValueError('Invalid saved orthogonal reference')
            if saved is None:
                saved=OrthogonalView(uuid4().hex,f'Orthogonal {len(orthogonals)+1}',view.path_id,view.source_id).updated_from(view)
                orthogonals=(*orthogonals,saved)
            view=replace(saved.for_cell(view.cell_id),show_pathline=view.show_pathline,recalled_measurement_id=view.recalled_measurement_id)
            self.selected_orthogonal_id=saved.view_id
        views=tuple(v for v in self.annotations.views if v.cell_id!=view.cell_id
            and not (view.kind=='orthogonal' and v.orthogonal_id==view.orthogonal_id))
        self._commit(self.annotations.paths,(*views,view),orthogonals)

    def put_view(self, view):
        if view.kind=='orthogonal' and view.orthogonal_id:
            saved=self.orthogonal(view.orthogonal_id)
            if saved is None:raise ValueError('Saved view no longer exists')
            from .cpr import arc_length_mm
            updated=replace(saved.updated_from(view),position_mm=min(view.position_mm,arc_length_mm(self.get(view.path_id))))
            views=tuple(view if v.cell_id==view.cell_id else v for v in self.annotations.views)
            orthogonals=tuple(updated if o.view_id==saved.view_id else o for o in self.annotations.orthogonals)
            self._commit(self.annotations.paths,views,orthogonals)
        else:self.assign_view(view)

    def remove_view(self, cell_id):
        self._commit(self.annotations.paths,tuple(v for v in self.annotations.views if v.cell_id!=cell_id))

    def put(self, path):
        paths = tuple(path if p.path_id == path.path_id else p for p in self.annotations.paths)
        from .cpr import arc_length_mm
        previous=self.get(path.path_id)
        orthogonals=self.annotations.orthogonals
        if previous and (previous.points,previous.smooth,previous.smoothing_method,previous.smooth_support)!=(path.points,path.smooth,path.smoothing_method,path.smooth_support):
            length=arc_length_mm(path)
            orthogonals=tuple(replace(o,position_mm=min(o.position_mm,length)) if o.path_id==path.path_id else o for o in orthogonals)
        self._commit(paths if previous else (*paths, path),orthogonals=orthogonals)

    def new(self, source: PathSource):
        if self.draft is not None:
            raise ValueError('Finish or cancel the current drawing first')
        if len(self.annotations.paths) >= 256:
            raise ValueError('This case already has 256 paths')
        self.draft = (uuid4().hex, f'Vessel path {len(self.annotations.paths) + 1}', source, ())
        self.selected_id = self.selected_point = None

    def add(self, physical):
        if self.draft is None:
            raise ValueError('Start a new path first')
        identity, name, source, points = self.draft
        physical = point(physical)
        if not source.contains(physical):
            raise ValueError('Place the point inside the source image')
        if any(dist(p, physical) < .01 for p in points):
            return False
        if len(points) >= MAX_POINTS:
            raise ValueError('Path reached its 4096 control-point limit')
        self.draft = (identity, name, source, (*points, physical))
        return True

    def finish(self, user=None):
        if self.draft is None:
            return
        identity, name, source, points = self.draft
        from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION
        item = VesselPath(identity, name, self.annotations.case_id, source, points,
                          created_by=Attribution.capture(user) if user is not None else LEGACY_ATTRIBUTION)
        self.put(item)
        self.draft = None
        self.selected_id = identity

    def cancel(self):
        self.draft = None
        self.selected_point = None

    def update(self, **changes):
        original = self.get()
        if original is None:
            raise ValueError('Select a completed vessel path')
        if changes.get('smooth') is False:changes['smooth_support'] = None
        self.put(replace(original, **changes))

    def smooth(self):
        from .interpolation import INTERPOLATING_METHOD
        self.update(smooth=True, smoothing_method=INTERPOLATING_METHOD, smoothing_iterations=2, smooth_support=None)

    def begin_edit(self):
        if self.history:self.history.measurements.begin_transaction()
        self.editing = self.annotations
        self._edit_deformation = None
        self._edit_selection = self.selected_id, self.selected_point

    def preview_deformation(self, deformation, delta):
        if self.editing is None or self.get() is None or self.get().path_id != deformation.path.path_id:
            raise ValueError('Path editing context changed')
        initial = next((p for p in self.editing.paths if p.path_id == deformation.path.path_id),None)
        if initial != deformation.original_path:raise ValueError('Drag snapshot no longer belongs to this edit transaction')
        changed = deformation.displaced(delta)
        self._edit_deformation = deformation
        self._commit(tuple(changed if p.path_id == changed.path_id else p for p in self.annotations.paths))
        self.selected_point = deformation.index

    def end_edit(self, cancel=False):
        selection = self._edit_selection
        deformation = self._edit_deformation
        refinement_only = bool(self._edit_deformation and self.get(self._edit_deformation.path.path_id) == self._edit_deformation.path)
        if refinement_only and self.editing is not None and not cancel:
            # A click or a return-to-start must not persist temporary handles or
            # the captured smoothing support, dirty the case, or consume Redo.
            self._commit(self.editing.paths, self.editing.views, self.editing.orthogonals)
        if not cancel and self.editing is not None:
            # Preview changes only anchors. Reconcile dependent positions once,
            # inside the same existing transaction, after the gesture finishes.
            for path in self.annotations.paths:
                old = next((p for p in self.editing.paths if p.path_id == path.path_id), None)
                if old is not None and (old.points,old.smooth_support) != (path.points,path.smooth_support):
                    from .cpr import arc_length_mm
                    length = arc_length_mm(path)
                    orthogonals = tuple(replace(o, position_mm=min(o.position_mm,length))
                        if o.path_id == path.path_id else o for o in self.annotations.orthogonals)
                    self._commit(self.annotations.paths, orthogonals=orthogonals)
        before, self.editing = self.editing, None
        self._edit_deformation = self._edit_selection = None
        if self.history:
            self.history.measurements.end_transaction(cancel)
        elif before is not None and before != self.annotations:
            if cancel:
                self.annotations = before; self.revision += 1
            else:
                self._undo.append(before); self._undo = self._undo[-100:]
                self._redo.clear()
        if (cancel or refinement_only) and selection is not None:
            self.selected_id, self.selected_point = selection
            if not cancel and deformation.original_index is not None:
                self.selected_id, self.selected_point = deformation.original_path.path_id, deformation.original_index

    def move(self, index, physical):
        item = self.get()
        if item is None or not 0 <= index < len(item.points):
            raise ValueError('Select a valid control point')
        points = list(item.points); points[index] = point(physical)
        self.update(points=tuple(points))
        self.selected_point = index

    def insert(self, after, physical):
        item = self.get()
        if item is None or type(after) is not int or not 0 <= after < len(item.points):
            raise ValueError('Select a control point to insert after')
        points=(*item.points[:after + 1], point(physical), *item.points[after + 1:])
        if item.smooth_support is None:
            self.update(points=points)
        else:
            from .point_navigation import control_point_arcs_mm
            from .refinement import reanchor,at_arc,curve_arcs
            arcs=control_point_arcs_mm(item)
            if after == len(item.points)-1:
                # Explicit append extends the represented curve by a new chord.
                from .smooth_support import SmoothSupport
                from .refinement import curve_arcs
                curve=(*item.curve,point(physical));positions=tuple(curve_arcs(curve))
                support=SmoothSupport(points,(*tuple(arcs),positions[-1]),curve,positions)
                self.put(replace(item,points=points,smooth_support=support))
            else:
                position=(arcs[after]+arcs[after+1])/2
                reference=at_arc(item.curve,curve_arcs(item.curve),position)
                references=(*item.points[:after+1],reference,*item.points[after+1:])
                self.put(reanchor(item,points,(*arcs[:after+1],position,*arcs[after+1:]),references,(after,after+1)))
        self.selected_point = after + 1

    def delete_point(self):
        item = self.get(); index = self.selected_point
        if item is None or index is None:
            raise ValueError('Select a control point first')
        if len(item.points) <= 2:
            raise ValueError('A completed path must keep at least two points')
        points=tuple(p for i,p in enumerate(item.points) if i != index)
        if item.smooth_support is None:
            self.update(points=points)
        elif index in (0,len(item.points)-1):
            # Endpoint deletion trims represented geometry to its next ordered
            # knot; the surviving original anchors and detail keep their order.
            from .point_navigation import control_point_arcs_mm
            from .refinement import curve_arcs,at_arc
            from .smooth_support import SmoothSupport
            arcs=control_point_arcs_mm(item);curve=item.curve;s=curve_arcs(curve)
            lo,hi=(arcs[1],s[-1]) if index==0 else (0.,arcs[-2])
            import numpy as np
            stations=np.unique(np.r_[lo,s[(s>lo)&(s<hi)],hi])
            trimmed=tuple(at_arc(curve,s,t) for t in stations)
            knots=arcs[1:]-lo if index==0 else arcs[:-1]
            base=replace(item,points=points,smooth_support=None)
            references=list(points)
            endpoint=0 if index==0 else -1
            references[endpoint]=trimmed[endpoint]
            support=SmoothSupport(tuple(references),tuple(knots),trimmed,tuple(stations-lo))
            self.put(replace(base,smooth_support=support))
        else:
            from .point_navigation import control_point_arcs_mm
            from .refinement import reanchor
            arcs=control_point_arcs_mm(item)
            self.put(reanchor(item,points,tuple(a for i,a in enumerate(arcs) if i!=index)))
        self.selected_point = None

    def delete(self):
        self._commit(tuple(p for p in self.annotations.paths if p.path_id != self.selected_id))
        self.selected_id = self.selected_point = None

    def undo(self):
        self.cancel()
        if self.history:return self.history.measurements.undo()
        if self._undo:
            self._redo.append(self.annotations); self.annotations = self._undo.pop()
            self.selected_id = self.selected_point = None; self.revision += 1

    def redo(self):
        self.cancel()
        if self.history:return self.history.measurements.redo()
        if self._redo:
            self._undo.append(self.annotations); self.annotations = self._redo.pop()
            self.selected_id = self.selected_point = None; self.revision += 1


def validate_sources(annotations, imaging):
    from piriview.imaging.models import LoadedImageDataset
    if not isinstance(annotations, VascularAnnotations):
        raise ValueError('Invalid vascular annotation collection')
    for path in annotations.paths:
        data = imaging.loaded_dataset(path.source.image_id)
        if not isinstance(data, LoadedImageDataset) or PathSource.from_dataset(data) != path.source:
            raise ValueError(f'Vessel path "{path.name}" has missing or incompatible source geometry')
