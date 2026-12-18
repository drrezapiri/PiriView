"""Exercise genuine Qt views in temporary projects. One scenario per process."""
import os
import sys
import time
import tempfile
from pathlib import Path
from dataclasses import replace
from zipfile import ZipFile

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtGui import QMouseEvent
from PySide6.QtCore import Qt, QPointF
import capture
from capture import shot, settle, window, drag, CollageLayout
from viewer import layout
from regions import start, select, choose
from piriview.app.vascular import path_plane
from piriview.ui.vascular.presenter import VascularPresenter
from piriview.vascular.measurements import path_length
from piriview.vascular.models import PathSource
from piriview.vascular.slab import SlabSettings


def wait(fn):
    stop = time.monotonic()+80
    while not fn():
        QTest.qWait(20)
        if time.monotonic()>stop:
            raise TimeoutError(str(r.failed))
    settle()


def point(x, z, y=0):
    return g.patient_point(depth+z/dz, height+y/dx, width+x/dx)


def pixel(v, row, col):
    return (v.image_label.image_to_widget(row,col)+QPointF(v.image_label.pos())).toPoint()


def gesture(p, end=None, cell=0):
    c.select_cell(cell)
    c.navigate_to_patient_point(cell, ident, p)
    settle()
    plane = path_plane(c,cell)
    v = w.viewports[cell]
    a = pixel(v,*plane.pixel(p))
    left, ctrl = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier
    if end is None:
        QTest.mouseClick(v,left,ctrl,pos=a)
    else:
        b = pixel(v,*plane.pixel(end))
        QTest.mousePress(v,left,ctrl,a)
        QApplication.sendEvent(v,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(b),
            QPointF(v.mapToGlobal(b)),Qt.MouseButton.NoButton,left,ctrl))
        QTest.mouseRelease(v,left,ctrl,b)
    settle()


def panel(name):
    shot(ui.panel,name)


def view(name, cell=0):
    shot(w.viewports[cell],name)


def notify():
    c.notify_vascular_changed()
    settle()


def manual():
    ui.generation_section.toggle.setChecked(True)
    ui.manual_section.toggle.setChecked(True)
    c.select_cell(0)
    ui.new_button.click()
    view('initial')
    shot(w,key+'overview')
    for i,coords in enumerate(anchors):
        gesture(point(*coords))
        if i in (0,2):
            view(key+str(i))
    panel(key+'manual')
    ui.finish_button.click()
    ui.path_section.toggle.setChecked(True)
    ui.points_toggle.setChecked(True)
    view(key+'done')
    panel(key+'points')
    print(s.get().points,path_length(s.get()))
    if key=='straight':
        ui.edit_button.setChecked(True)
        gesture(point(0,0),point(8,0))
        view('mistake')
        print(s.get().points)
        gesture(point(8,0),point(0,0))
        view('repaired')
        ui.undo_button.click()
        ui.redo_button.click()
        ui.points.setCurrentRow(1)
        ui.insert_button.setChecked(True)
        gesture(point(0,24))
        view('insert')
        panel('inserted')
        ui.edit_mode.setCurrentIndex(1)
        ui.radius_mode.setCurrentIndex(1)
        panel('flexible')
    ui.smooth_button.click()
    view(key+'smooth')
    print('smooth',path_length(s.get()),len(s.get().curve))


def add(name, points):
    s.new(PathSource.from_dataset(data))
    for coords in points:
        s.add(point(*coords))
    s.finish(c.current_user)
    s.update(name=name)
    notify()
    print(name,path_length(s.get()),len(s.get().curve))
    return s.get().path_id


def tracking():
    ui.generation_section.toggle.setChecked(True)
    t = ui.tracking
    t.section.toggle.setChecked(True)
    t.method.setCurrentIndex(int(mode!='ct'))
    c.select_cell(0)
    for role,coords in [('start',(0,-40)),('end',(0,40))]:
        t.arm(role)
        gesture(point(*coords))
        print(role,t.status.text())
    if mode=='ct':
        t.advanced.toggle.setChecked(True)
    panel(mode+'setup')
    view(mode+'placed')
    t.calculate()
    wait(lambda:not t.running)
    print(t.status.text())
    panel(mode+'result')
    view(mode+'preview')
    if mode!='gap':
        t.commit()
        ui.path_section.toggle.setChecked(True)
        panel(mode+'accepted')
        print(path_length(s.get()),s.get().method)
    t.cancel_session()


def ready(i):
    wait(lambda:i in r.results and r.results[i][0]==r.wanted.get(i) and not r.results[i][1].preview)


def show(i, kind, **settings):
    c.select_cell(i)
    ui.views_section.toggle.setChecked(True)
    (r.orthogonal_section if kind=='orthogonal' else r.cpr_section).toggle.setChecked(True)
    r.show(kind)
    settle()
    assert s.view(i),r.status.text()
    ready(i)
    change(i, center=170.,width=420.,automatic_window=False,**settings)


def change(i, **settings):
    c.select_cell(i)
    r.change(i,**settings)
    settle()
    ready(i)


def study():
    add(source,anchors)
    ui.path_section.toggle.setChecked(True)
    ui.edit_button.setChecked(True)
    view(key+'raw')
    show(1,'straightened')
    show(2,'orthogonal',position_mm=path_length(s.get())/2,fov_mm=22)
    print('before',r.results[2][1].position_mm)
    view(key+'unsm',1)
    view(key+'unsmo',2)
    if not big:
        ui.smooth_button.click()
    ready(1)
    ready(2)
    print('smooth',path_length(s.get()),len(s.get().curve))
    view(key+'sm')
    view(key+'smo',2)
    if big:
        show(1,'stretched',fov_mm=170,rotation_deg=42)
        view('longfield',1)
        return
    for kind in ('straightened','stretched','projected'):
        show(1,kind)
        for q in (0,90):
            change(1,rotation_deg=q)
            view(key+kind[:4]+str(q),1)
            print(kind,q,r.fov_label.text())
        if kind=='stretched':
            for q in (14,100):
                change(1,rotation_deg=0,fov_mm=q)
                print(r.fov_label.text())
                view(key+'field'+str(q),1)
            change(1,fov_mm=None)
        change(1,rotation_deg=0)
    show(1,'stretched')
    r.rotation_section.toggle.setChecked(True)
    change(1,rotation_deg=35)
    panel(key+'rotation')
    view(key+'angle',1)
    c.change_view(1,'rotate',33.)
    w.view_controls.fit.click()
    view(key+'roll',1)


def measure(pos, radius):
    change(2,position_mm=pos,fov_mm=18.,show_pathline=False)
    m = ui.measurements
    m.section.toggle.setChecked(True)
    pl = c.measurement_tools.target(2).plane
    rr,cc = (np.array(pl.shape)-1)/2
    step = np.linalg.norm(pl.column_step)
    values = r.results[2][1].reslice.values
    print('grid',pl.shape,step,'midpoint count area',np.sum(values>=170)*step*np.linalg.norm(pl.row_step))
    view(key+'section'+str(pos),2)
    count = len(c.measurements.records())
    if not m.buttons['distance'].isChecked():
        m.buttons['distance'].click()
    drag(w.viewports[2],(rr,cc-radius/step),(rr,cc+radius/step))
    assert len(c.measurements.records())==count+1
    print('line',c.measurements.records()[-1].length_mm)
    view(key+'line'+str(pos),2)
    panel(key+'metric'+str(pos))


def profile():
    c.select_cell(1)
    d = r.diameters
    d.buttons[1].click()
    wait(lambda:d.graphs[1].profile is not None or bool(d.failed))
    p = d.graphs[1].profile
    assert p,d.failed
    for pos in (24,40,48):
        i = np.argmin(np.abs(np.array(p.distance_mm)-pos))
        print('profile',p.distance_mm[i],p.diameter_mm[i],p.area_mm2[i],p.reasons[i])
    view(key+'graph',1)
    shot(w,key+'results')


def experiment():
    trunk = add('Trunk',anchors)
    ui.path_section.toggle.setChecked(True)
    if source=='Aorta':
        add('Left',[(0,18),(14,20.5),(27,23)])
        add('Right',[(0,18),(-25,14)])
        add('Anterior',[(0,32),(0,26,-25)])
        s.select(trunk)
        notify()
        panel('routes')
        view('branches')
        view('anterior',2)
        ui.smooth_button.click()
        w.tool_palettes.select('3d')
        shot(w,'launchv')
        import volume_capture
        volume_capture.output = output
        volume_capture.freeze(c,'aorta',item)
        w.tool_palettes.select('workspace')
    show(1,'straightened')
    panel(key+'cpr')
    show(2,'orthogonal',position_mm=path_length(s.get())/2,fov_mm=24)
    panel(key+'ortho')
    shot(w,key+'compare')
    view(key+'axial',3)
    view(key+'strip',1)
    view(key+'cross',2)
    if source=='Aorta':
        show(3,'projected')
        for q in (0,45,90):
            change(3,rotation_deg=q)
            view('overlap'+str(q),3)
        for kind in ('thin','mip','minip','average'):
            change(1,slab=SlabSettings(kind,12),rotation_deg=0)
            view('depth'+kind,1)
        r.slab_controls.advanced.toggle.setChecked(True)
        panel('slab')
        change(1,slab=SlabSettings(),rotation_deg=0)
    if source=='Oblique':
        measure(40,5)
    else:
        measure(24,5)
        measure(48,3)
    if source=='Focal':
        from piriview.measurements.roi import analytic_area,perimeter_mm
        m = ui.measurements
        if m.buttons['distance'].isChecked():
            m.buttons['distance'].click()
        m.contour.start()
        wait(lambda:len(c.measurements.records())==3)
        contour = c.measurements.records()[-1]
        print('contour',analytic_area(contour),perimeter_mm(contour))
        view('boundary',2)
        panel('contour')
        c.segmentation.set_label_visible(item.segmentation_id,1,True)
        c.segment_tools.changed()
        settle()
        view('layer',1)
        view('overlay',2)
    profile()
    if source=='Aorta':
        save()
        from unittest.mock import patch
        from PySide6.QtWidgets import QFileDialog
        import nibabel as nib
        w.tool_palettes.select('segment')
        select(c,1)
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(Path('Again.nii.gz').resolve()),'')):
            w.segment_presenter.export(False)
        shot(p,'writtenv')
        src,dst = [nib.load(k+'.nii.gz') for k in ('AortaMask','Again')]
        np.testing.assert_array_equal(src.affine,dst.affine)
        np.testing.assert_array_equal(src.get_fdata(),dst.get_fdata())
        print('Mask round trip passed')


def save():
    path = Path('Artery.piriview').resolve()
    c.save_project(c.capture_project(w.project_presentation()),path)
    fresh = window()
    fresh.resize(1360,1100)
    k = fresh.controller
    doc,res = k.read_project(path)
    k.commit_project(k.prepare_project(doc,res),path,k.project_stamp())
    settle()
    assert k.vascular.annotations == s.annotations
    assert k.measurements.records()==c.measurements.records()
    np.testing.assert_array_equal(k.segmentation.maps()[0].values,item.values)
    print('restored',k.workspace if hasattr(k,'workspace') else '',k.vascular.selected_id,s.selected_id)
    fresh.tool_palettes.select('workspace')
    ui2 = fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    ui2.path_section.toggle.setChecked(True)
    fresh.resize(1360,1100)
    wait(lambda:len(ui2.cpr.results)==3)
    shot(fresh,'reopen')
    shot(ui2.panel,'savedpaths')
    fresh.hide()


def render():
    import volume_render as renderer
    renderer.root = output
    study = renderer.Study('aorta')
    for name,direction in [('frontv',renderer.FRONT),('sidev',renderer.SIDE)]:
        study.take(name,replace(study.base,visible_labels=(1,),surface_smoothing='medium'),direction,1.14)
    study.close()


if __name__=='__main__':
    output = Path(sys.argv[1]).resolve()
    capture.output = output/'raw'
    source,mode = sys.argv[2:4]
    key = source.lower()
    app = QApplication([])
    if mode=='render':
        render()
        sys.exit()
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        with ZipFile(output/'PiriView_Tutorial_Dataset.zip') as archive:
            for n in archive.namelist():
                if n.startswith('Vascular/'+source+'/'):
                    Path(Path(n).name).write_bytes(archive.read(n))
        big = source=='Long'
        width,height,depth,dx,dz = (80,72,200,.8,1.5) if big else (64,64,104,.5,.5)
        mask = 'Gap' if mode=='gap' else source+'Mask'
        w,c,p,_ = start(source,(mask,),depth)
        select(c,1)
        item = c.segmentation.maps()[0]
        ident = item.target_dataset_id
        data = c.imaging.loaded_dataset(ident)
        g = data.mpr_geometry
        print('grid',g,point(0,0))
        layout(w,CollageLayout.GRID,(ident,'coronal',height),(ident,'axial',depth),
               (ident,'sagittal',width),(ident,'axial',depth))
        for i in range(4):
            c.set_window_level(i,170,420)
        if mode not in ('mask','gap'):
            c.segmentation.set_label_visible(item.segmentation_id,1,False)
            c.segment_tools.changed()
        choose(w.viewer_toolbar.workspace_selector,'vascular')
        w.tool_palettes.select('workspace')
        settle()
        ui = w.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        s,r = ui.service,ui.cpr
        anchors = [(0,-48),(0,0),(0,48)]
        if source=='Curve':
            anchors = [(17*np.sin(np.pi*i/8),12*i-48) for i in range(9)]
        if source=='Tortuous':
            anchors = [(11*np.sin(np.pi*i/4),6*i-48) for i in range(17)]
        if source=='Oblique':
            anchors = [(-24,-32),(24,32)]
        if big:
            anchors = [(0,-285),(0,285)]
        try:
            if mode=='manual':
                manual()
            elif mode in ('ct','mask','gap'):
                tracking()
            elif mode=='guide':
                ui.generation_section.toggle.setChecked(True)
                t = ui.tracking
                t.section.toggle.setChecked(True)
                c.select_cell(0)
                for role,z in [('start',-40),('end',40),('guide',0)]:
                    t.arm(role)
                    gesture(point(0,z))
                t.calculate()
                wait(lambda:not t.running)
                print(t.status.text())
                view('guided')
                panel('constraints')
                t.commit()
                print('guided',path_length(s.get()),ui.paths.item(0).toolTip())
                t.mode.setCurrentIndex(1)
                t.arm('end')
                gesture(point(0,48))
                t.calculate()
                wait(lambda:not t.running)
                print(t.status.text())
                panel('append')
                view('extended')
                t.commit()
                print('extended',path_length(s.get()))
            elif mode=='paint':
                add(source,anchors)
                show(1,'straightened',fov_mm=22)
                show(2,'orthogonal',position_mm=48,fov_mm=18)
                c.segmentation.set_label_visible(item.segmentation_id,1,True)
                c.segment_tools.changed()
                w.tool_palettes.select('segment')
                select(c,1)
                p.diameter.setValue(2.)
                p.eraser_button.click()
                settle()
                target = c.segment_tools.target(2)
                rr,cc = (np.array(target.shape)-1)/2
                ref = item.values.copy()
                view('intact',2)
                drag(w.viewports[2],(rr,cc),(rr,cc+2))
                revised = c.segmentation.get(item.segmentation_id).values
                print('changed',np.count_nonzero(ref!=revised))
                assert np.any(ref!=revised)
                view('erased',2)
                view('nativegap',3)
                shot(p,'brushcontrol')
                p.undo_button.click()
                np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values,ref)
                view('backagain',2)
            elif mode=='extra':
                add(source,anchors)
                if source=='Tortuous':
                    show(1,'straightened',fov_mm=22)
                    show(2,'orthogonal',position_mm=15,fov_mm=18)
                    for suffix in ('before','after'):
                        if suffix=='after':
                            ui.smooth_button.click()
                            ready(1)
                            ready(2)
                        for i in (0,1,2):
                            view(suffix+str(i),i)
                        q = r.results[2][1].reslice
                        print(suffix,q.values.shape,np.sum(q.values>=170)*.25)
                elif source=='Focal':
                    show(1,'straightened',fov_mm=24)
                    show(2,'orthogonal',position_mm=48,fov_mm=18)
                    measure(48,3)
                    c.change_view(2,'rotate',33.)
                    w.view_controls.fit.click()
                    view('rolledline',2)
                    c.select_cell(1)
                    settle()
                    m = ui.measurements
                    if not m.buttons['distance'].isChecked():
                        m.buttons['distance'].click()
                    q = r.results[1][1].reslice
                    rr,cc = (np.array(q.values.shape)-1)/2
                    drag(w.viewports[1],(rr-48,cc-10),(rr-48,cc+10))
                    print('records',len(c.measurements.records()),c.measurements.records()[-1].length_mm)
                    view('stripline',1)
                    panel('sheetline')
                    c.change_view(1,'rotate',33.)
                    w.view_controls.fit.click()
                    view('stripturn',1)
            elif mode=='study':
                study()
            else:
                experiment()
        finally:
            ui.tracking.worker.stop()
            r.shutdown()
            w.hide()
