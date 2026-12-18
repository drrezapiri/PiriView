"""Reproduce the pulmonary exercises using real application views in a disposable profile."""
from dataclasses import replace
from pathlib import Path
import os
import sys
import tempfile
from threading import Event
import time

import nibabel as nib
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

import capture
from capture import shot, settle, window, ImportReviewDialog, ImportRole
from regions import choose
import lung_case as case
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.mask_volume import MaskVolumeDialog
from piriview.ui.vascular.section import ToolSection
from piriview.ui.workspaces.lung_segmentation import LungSegmentation
from piriview.ui.workspaces.lung_quick import LungQuickPerfusion
from piriview.ui.workspaces.lung_results import LungResults
from piriview.ui.workspaces.lung_postprocessing import LungPostprocessing
from piriview.ui.package_editor import PackageEditor
from piriview.segmentation.packages import PackageLibrary
from piriview.segmentation.exporting import export_labelmap
from piriview.segmentation.perfusion_fraction import calculate
from piriview.app import lung_quick


def wait(fn):
    stop = time.monotonic()+35
    while not fn():
        QTest.qWait(20)
        if time.monotonic()>stop:
            raise TimeoutError(fn)
    settle()


def grab(widget, stem):
    shot(widget, tag+'-'+stem)


def read(name):
    return np.asarray(nib.load(name+'.nii.gz').dataobj)


def open_pair():
    scan = c.scan_import([Path(n+'.nii.gz') for n in (ct, image, mask)])
    d = ImportReviewDialog(c, scan, w)
    d.resize(1250, 550)
    d.show()
    settle()
    ids = {x.name.split('.')[0]: x.key for x in scan.candidates}
    d.ct_checks[ids[ct]].click()
    i = next(i for i, a in enumerate(scan.candidates) if a.key == ids[mask])
    choose(d.roles[i], ImportRole.SEGMENTATION)
    choose(d.targets[i], ids[ct])
    d.reviewed.setChecked(True)
    grab(d, 'import')
    c.commit_import(c.prepare_import(scan, d.choices(), replace_workspace=True))
    d.reject()
    choose(w.viewer_toolbar.workspace_selector,'lung')
    w.tool_palettes.select('workspace')
    settle()
    p = w.workspace_manager.context_area.currentWidget()
    from PySide6.QtWidgets import QComboBox, QRadioButton, QPushButton
    combos = {a.accessibleName(): a for a in p.findChildren(QComboBox)}
    choose(combos['Background'], ids[ct])
    choose(combos['Overlay'], ids[image])
    grab(p,'separate')
    f = FusionWindow(c,w,background_id=ids[ct],overlay_id=ids[image])
    f.resize(1250,960)
    f.show()
    f.center.setValue(-300)
    f.width.setValue(1500)
    f.name_edit.setText('Review '+image)
    QTest.qWait(250)
    print(f.status.text())
    grab(f,'fusion')
    if image == 'Shift':
        f.manual_box.setChecked(True)
        f.translations[0].setValue(-9)
        QTest.qWait(250)
        grab(f,'adjust')
        f.reject()
        return
    f.confirm.click()
    f.commit_button.click()
    assert f.result_descriptor, f.status.text()
    identity = f.result_descriptor.dataset_id
    next(a for a in p.findChildren(QRadioButton) if a.text()=='Existing Fusion series').click()
    choose(combos['Existing Fusion series'],identity)
    grab(p,'existing')
    next(a for a in p.findChildren(QPushButton) if a.text()=='Load Volumes').click()
    assert w.workspace_presentations.current_fusion()==identity
    return p, identity


def station():
    for i in range(3):
        data = c.imaging.loaded_dataset(c.navigation.context(i)['dataset_id']) if i else None
        if not i:
            data = c.imaging.loaded_dataset(c.imaging.fusion_descriptor(c.navigation.context(0)['dataset_id']).base_dataset_id)
        z = (17 if tag == 'Stage' else 20 if tag == 'Tiny' else 0)
        index = int(round((z-data.mpr_geometry.origin[2])/data.mpr_geometry.slice_step[2]))
        c.set_slice(i,index)
        if i==1:
            c.set_window_level(i,-300,1500)
        if i==2:
            c.set_window_level(i,30,80) if image!='Tenfold' else c.set_window_level(i,300,800)
    c.select_cell(0)
    settle()


def apply_mask():
    sections[1].toggle.setChecked(True)
    d = MaskVolumeDialog(c, original, w)
    d.show()
    d.name.setText('Study '+tag)
    d.select_all(True)
    if tag in ('Right','Left'):
        for i in range(d.labels.count()):
            if d.labels.item(i).text()!=tag:
                d.labels.item(i).setCheckState(Qt.CheckState.Unchecked)
    d.crop.setChecked(tag in ('Crop','Stage'))
    grab(d,'mask')
    d.create.click()
    assert d.result_id,d.message.text()
    grab(d,'created')
    d.reject()
    w.workspace_presentations.load_fusion(d.result_id)
    station()
    grab(w,'masked')
    grab(w.viewports[0],'inside')
    sections[2].toggle.setChecked(True)
    wait(ui.generate.isEnabled)
    print('range',ui.range,ui.source.background.shape,ui.source.overlay.shape)
    return d.result_id


def check(item, expected, name):
    v = item.values.transpose(2,1,0)
    if expected is not None:
        if expected.shape!=v.shape:
            bounds=np.where(domain)
            expected=expected[tuple(slice(a.min(),a.max()+1) for a in bounds)]
        np.testing.assert_array_equal(v,expected)
    src = lung_quick.capture(c, fusion, item.segmentation_id)
    fraction = calculate(src.snapshot,src.classes,Event())
    check = case.record(v,1 if tag=='Stage' else 2)
    print(name, check)
    np.testing.assert_allclose([fraction.defect_mm3,fraction.normal_mm3,fraction.percent],
        [check['defect_ml']*1000,check['normal_ml']*1000,check['percent']])
    out = Path(name+'.nii.gz')
    export_labelmap(item,out)
    result = nib.load(out)
    np.testing.assert_array_equal(np.asarray(result.dataobj),v)
    np.testing.assert_allclose(result.affine,np.diag([-1,-1,1,1])@item.affine)
    sections[4].toggle.setChecked(True)
    wait(lambda: quick.value.text()==f'{fraction.percent:.1f}%')
    grab(p,name+'-value')
    grab(w.viewports[0],name+'-slice')
    grab(w,name+'-all')


def generate(cut):
    key = 'raw'+str(cut).replace('.','p')
    sections[2].toggle.setChecked(True)
    ui.cutoff.setValue(cut)
    assert ui.cutoff.value()==cut
    ui.preview.setChecked(True)
    wait(lambda: ui.image is not None and ui.highlight)
    grab(w.viewports[0],key+'-flash')
    grab(p,key+'-slider')
    ui.generate.click()
    settle()
    assert 'Created' in ui.message.text(),ui.message.text()
    item=c.segmentation.get(results.selected_id)
    expected=case.classify(s,domain,cut) if image!='Coarse' else case.coarse_reference(s,domain)
    check(item,expected,key)
    return item


def pick(item):
    row=next(results.list.item(i) for i in range(results.list.count())
        if results.list.item(i).data(Qt.ItemDataRole.UserRole)==item.segmentation_id)
    results.list.setCurrentItem(row)
    settle()
    assert results.selected_id==item.segmentation_id


def apply(raw,name,ops):
    pick(raw)
    sections[3].toggle.setChecked(True)
    ed = PackageEditor(post.library,None,w)
    ed.show()
    ed.name.setText('Study '+name)
    for op in ops:
        choose(ed.new_operation,op)
        ed.add.click()
        choose(ed.controls.scope,'volume')
        if op=='remove_small':
            ed.controls.limit.setValue(60)
        if op in ('smooth','erode','dilate','open','close'):
            ed.controls.radius.setValue(2)
        if op=='fill_holes':
            ed.controls.limit.setValue(0)
    grab(ed,name+'-editor')
    ed.save()
    assert ed.saved,ed.status.text()
    post.reload(ed.saved.package_id)
    grab(p,name+'-apply')
    assert post.apply.isEnabled(),post.status.text()
    post.apply.click()
    settle()
    assert post.status.text().startswith('Created'),post.status.text()
    item=c.segmentation.get(results.selected_id)
    if tag=='Stage':
        from scipy.ndimage import label
        prior=case.classify(s,domain,20)
        lab,n=label(prior==1)
        expected=np.where(domain,np.where((lab!=0)&(np.bincount(lab.flatten())[lab]>=60),1,2),0)
    else:
        expected=case.independent(case.classify(s,domain,20),ops)
    check(item,expected,name)
    return item


def restore():
    path=Path('Study.piriview').resolve()
    c.save_project(c.capture_project(w.project_presentation()),path)
    fresh=window()
    fresh.resize(1410,1090)
    k=fresh.controller
    doc,res=k.read_project(path)
    k.commit_project(k.prepare_project(doc,res),path,k.project_stamp())
    settle()
    assert fresh.workspace_manager.active_id=='lung'
    assert fresh.workspace_presentations.current_fusion()==fusion
    for m in c.segmentation.maps():
        after=k.segmentation.get(m.segmentation_id)
        np.testing.assert_array_equal(after.values,m.values)
        assert after.association==m.association
    fresh.tool_palettes.select('workspace')
    panel=fresh.workspace_manager.context_area.currentWidget()
    r=panel.findChild(LungResults)
    a=panel.findChild(LungSegmentation)
    wait(a.generate.isEnabled)
    assert r.selected_id == results.selected_id
    assert a.cutoff.value() == -5 and ui.cutoff.value() == 20
    print('restore',r.selected_id==results.selected_id,a.cutoff.value(),ui.cutoff.value())
    grab(fresh,'reopen')
    grab(panel,'restored')
    fresh.hide()


def snapshots(raw,clean):
    import volume_capture
    volume_capture.output=root
    for key,item in [('before',raw),('after',clean)]:
        volume_capture.freeze(c,tag+key,item)


def statistics(item, cell, value, key):
    c.select_cell(cell)
    c.segmentation.select((item.segmentation_id,value))
    c.segment_tools.changed()
    w.tool_palettes.select('stats')
    q=w.statistics_palette
    q.refresh(reset_inputs=True)
    settle()
    assert q.source.currentData()==c.navigation.context(cell)['dataset_id']
    print(q.source.currentText(),q.segments.selected())
    assert q.segments.selected()==((item.segmentation_id,value),)
    for checks in q.metric_checks.values():
        for metric,check in checks.items():
            check.setChecked(metric in ('region_count','volume_mm3','mean','sd_population'))
    settle()
    grab(q,key+'-settings')
    q.calculate_button.click()
    wait(lambda:not c.statistics.busy)
    print(q.status.text())
    values = {m.metric_id: m.value for m in q.last_result.metrics}
    print(key,values)
    roi=item.values.transpose(2,1,0)==value
    assert values['volume_mm3']==int(roi.sum())*2
    np.testing.assert_allclose(values['mean'],(s if cell==2 else read(ct))[roi].mean(dtype=float))
    q.show_history()
    r=q._results_window
    r.resize(1100,460)
    settle()
    for i in range(6):
        r.tabs.currentWidget().table.setColumnWidth(i,158)
    grab(r,key+'-table')
    r.hide()


def bundle():
    from piriview.ui.masked_export import capture_masked_package, MaskedExportDialog, export_masked_package
    pack=capture_masked_package(c.imaging,c.segmentation,fusion)
    dialog=MaskedExportDialog(pack)
    dialog.advanced.setChecked(True)
    dialog.validity.setChecked(True)
    dialog.resize(510,360)
    dialog.show()
    grab(dialog,'bundle')
    dialog.reject()
    export_masked_package(pack,Path('Bundle').resolve(),Event(),advanced=True,validity=True,unpacked=True)
    np.testing.assert_array_equal(read('Bundle/Overlay'),np.where(domain,s,np.nan))
    np.testing.assert_array_equal(read('Bundle/CT'),np.where(domain,read(ct),np.nan))
    np.testing.assert_array_equal(read('Bundle/Overlay-validity'),domain)
    np.testing.assert_array_equal(read('Bundle/Segmentation'),read(mask))
    print('Bundle OK')


def manual():
    from regions import create
    choose(w.viewer_toolbar.workspace_selector,'standard')
    original_id=c.imaging.fusion_descriptor(original).base_dataset_id
    c.assign_series_to_cell(original_id,cell_id=0)
    c.select_cell(0)
    c.set_slice(0,28)
    c.set_window_level(0,-300,1500)
    w.tool_palettes.select('segment')
    sc=w.segment_controls
    for v in (1,2):
        c.set_segment_visible(0,c.segmentation.maps()[0].segmentation_id,v,False)
    create(sc,'Outline','Both')
    choose(sc.mode_combo,'semi_auto')
    choose(sc.effect_tool_combo,'threshold')
    choose(sc.effect_scope,'volume')
    sc.threshold_minimum.setValue(-800)
    sc.threshold_maximum.setValue(-680)
    sc.effect_apply_button.click()
    settle()
    grab(w,'threshold')
    grab(sc,'tools')
    item,label=c.segmentation.label()
    print('Manual',label,int((item.values>0).sum()))
    np.testing.assert_array_equal(item.values.transpose(2,1,0)>0,domain)


def render():
    import volume_render as vr
    vr.root=root
    for prefix in ('Stage','Signal'):
        for name in ('before','after'):
            key=prefix+name
            study=vr.Study(key)
            state=replace(study.base,visible_labels=(1,))
            study.take(key,state,vr.FRONT,1.14)
            if name=='after':
                both=replace(state,visible_labels=(1,2),label_opacities=((2,.15),))
                study.take(key+'both',both,vr.FRONT,1.14,tab='Segments',
                           movie=5 if prefix=='Signal' else 0)
                study.take(key+'normal',replace(state,visible_labels=(2,)),vr.FRONT,1.14)
                study.take(key+'cut',replace(state,visible_labels=(1,2),clip_enabled=True,
                           cut_visible=True,cut_mode='segmentation',cut_dataset_id=None),(0.,-1.,-1.),1.16)
                study.take(key+'inner',replace(state,
                           heatmap_source_id=study.data.heatmap_sources[-1].source_id,
                           heatmap_maximum=60.),vr.FRONT,.83)
                study.take(key+'map',replace(state,visible_labels=(1,2),
                           heatmap_source_id=study.data.heatmap_sources[-1].source_id,
                           heatmap_maximum=60.),vr.FRONT,1.14)
            study.close()


if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    tag=sys.argv[2]
    capture.output=root/'raw'
    app=QApplication([])
    if tag=='Render':
        render()
        sys.exit()
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        stage=tag=='Stage'
        ct='Chest' if stage else 'Thoracic'
        mask='Expected' if tag=='Expected' else 'Pair' if stage else 'Repair' if tag=='Repair' else 'Offset' if tag=='Offset' else 'Sides'
        image='Flow' if stage else tag if tag in ('Partial','Later','Coarse','Tenfold','Shift') else 'Signal'
        for f in (root/'kit'/('Stage' if stage else 'Pulmonary')).iterdir():
            Path(f.name).write_bytes(f.read_bytes())
        domain=read(mask)==({'Right':1,'Left':2}[tag]) if tag in ('Right','Left') else read(mask)>0
        s=read(image)
        if image=='Partial':
            s=np.pad(s,((0,0),(0,0),(24,0)),constant_values=np.nan)
        w=window()
        w.resize(1410,1090)
        c=w.controller
        pair=open_pair()
        if pair:
            p,original=pair
            sections=p.findChildren(ToolSection)
            ui=p.findChild(LungSegmentation)
            post=p.findChild(LungPostprocessing)
            post.library=PackageLibrary(Path('packages.json'))
            post.reload()
            quick=p.findChild(LungQuickPerfusion)
            results=p.findChild(LungResults)
            station()
            grab(w,'overview')
            grab(w.viewports[0],'unmasked')
            if tag=='Expected':
                np.testing.assert_array_equal(read(mask),case.classify(s,read('Sides')>0,20))
                assert any(np.array_equal(item.values.transpose(2,1,0),read(mask)) for item in c.segmentation.maps())
                sys.exit()
            if tag=='Points':
                sync=w.scroll_sync_controls
                for i in range(3):
                    sync.member_boxes[i].setChecked(True)
                sync.toggle.click()
                c.set_slice(0,30)
                grab(w,'linked')
                sync.toggle.click()
                c.set_orientation(1,'coronal')
                c.set_orientation(2,'sagittal')
                w.crosshair_tool_button.setChecked(True)
                w.locator_checkbox.setChecked(True)
                assert c.navigate_to_patient_point(0,original,(-27.,3.,0.))
                grab(w,'locator')
                for i in (1,2):
                    c.set_orientation(i,'axial')
            if tag=='Offset':
                choose(w.viewer_toolbar.workspace_selector,'standard')
                c.assign_series_to_cell(c.imaging.fusion_descriptor(original).base_dataset_id,cell_id=0)
                c.set_slice(0,28)
                c.set_window_level(0,-300,1500)
                w.tool_palettes.select('segment')
                grab(w.viewports[0],'bad')
                sys.exit()
            if tag=='Points':
                sys.exit()
            if tag=='Manual':
                manual()
                sys.exit()
            fusion=apply_mask()
            if tag=='Stats':
                bundle()
            if tag=='Sweep':
                for cutoff in case.CUTS:
                    generate(cutoff)
            else:
                raw=generate(200 if tag=='Tenfold' else 20)
                if tag in ('Stage','Later','Signal','Ops','Stats','Tiny'):
                    for name in (['remove_small', 'keep_largest'] if tag=='Tiny' else ['remove_small'] if stage else case.RUNS if tag=='Ops' else ['clean']):
                        clean=apply(raw,name,case.RUNS[name])
                    if tag=='Stats':
                        statistics(raw,2,1,'low')
                        statistics(raw,2,2,'high')
                        statistics(raw,1,1,'ct')
                        statistics(clean,2,1,'processed')
                    if tag=='Signal':
                        restore()
                    if tag in ('Stage','Signal'):
                        snapshots(raw,clean)
        w.hide()
