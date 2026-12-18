"""Photograph AI authoring controls in a disposable local workspace. No models or runners."""
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea
import capture
from capture import settle, shot, MainWindow, UserIdentity, ImportRole
from piriview.ai.runtime.service import RuntimeJobService
from piriview.ai.registry.service import LocalModelRegistry
from piriview.ui.ai_models import AIModelManagerDialog
from piriview.ui.ai_engines import AIEnginesDialog
from piriview.ui.ai_experiment import AIExperimentDialog
from piriview.ui.ai_builder import ModelPackageBuilderDialog
from piriview.ui.ai_runtime import AIRuntimeDialog
from piriview.ui.batch_items import BatchItemsDialog
from piriview.ui.batch_workspace import DatasetSnapshotDialog
from piriview.ui.batch_inference import BatchInferenceDialog
from piriview.batch.models import Definition
from piriview.core.provenance import Attribution


def show(d, name, *size):
    if size:
        d.resize(*size)
    d.show()
    settle()
    shot(d, name)


def engine(w, registry, runtime, uid):
    d = AIEnginesDialog(w.ai_engines, w)
    show(d, "engines", 835, 465)
    d.advanced_button.click()
    show(d, "cpu", 835, 535)
    d.variant.setCurrentIndex(1)
    shot(d.advanced, "cuda")
    d.details_button.click()
    show(d, "details", 865, 790)
    d.close()
    r = AIRuntimeDialog(runtime, w)
    show(r, "setup")
    r.details_button.click()
    show(r, "technical", 865, 740)
    r.close()
    m = AIModelManagerDialog(registry, uid, w, runtime_service=runtime)
    show(m, "library", 1010, 823)
    b = ModelPackageBuilderDialog(registry, m)
    show(b, "builder", 900, 750)
    b.close()
    m.close()
    w.tool_palettes.select("ai")
    settle()
    shot(w.ai_palette, "palette")
    w.ai_palette.advanced_toggle.click()
    shot(w.ai_palette, "tools")


def cohort(w, kit, repeated=False):
    c = w.controller
    b = c.batch
    actions = w.batch_actions
    actions.show()
    manager = actions.dialog
    definition = Definition(uuid4().hex, 'Signal course', Attribution.capture(c.current_user),
                            'One reference per image.', (), ('image',), 'Inspect each map.')
    b.attach(b.create(Path('Signal.piribatch'), definition))
    ids = []
    for n in range(1, 13):
        name = f"Case_{n:03}" if repeated else f"shape_{n:03}"
        root = kit / ('Batch/Cases' if repeated else 'AI/Development') / name
        channel = 'Signal' if repeated else 'CT'
        scan = c.scan_import([root / (name + '_' + k + '.nii.gz') for k in (channel, 'Reference')])
        d = BatchItemsDialog(b, scan, manager)
        s = d.session
        keys = {item.name.split('.')[0]: item.key for item in scan.candidates}
        image = keys[name + '_' + channel]
        mask = keys[name + '_Reference']
        s.set_role(image, ImportRole.IMAGE)
        s.set_role(mask, ImportRole.SEGMENTATION)
        s.set_reference(mask, image)
        s.names[image] = name
        d.refresh()
        proposal, = s.proposals()
        viewer, prepared = s.prepare(proposal)
        s.confirm_preview(proposal)
        added, failed = s.add_ready()
        ids.append(added[0].case_id)
        viewer.clear_workspace()
        d.close()
    manager.refresh()
    cases = tuple(b.store.catalogue.case(cid) for cid in ids)
    form = DatasetSnapshotDialog(b.store.catalogue.definition, cases, manager, unified=True)
    form.dataset_id.setText('signal')
    form.confirmed.setChecked(True)
    show(form, 'snapshot', 870, 540)
    identity, title, selections = form.values()
    form.reject()
    root = Path('Signal.piridataset')
    dataset = b.create_dataset(selections, root, identity, title)
    dataset.publish(b.store)
    d = BatchInferenceDialog(actions, tuple(ids), manager)
    show(d, 'batch', 1000, 850)
    d.close()
    manager.hide()
    return root.resolve()


def experiment(w, registry, runtime, root):
    d = AIExperimentDialog(w, runtime_service=runtime, execution_service=w.ai_training,
                           open_engines=w._show_ai_engines, model_registry=registry,
                           open_models=w._show_ai_model_manager)
    show(d, 'start', 1040, 750)
    dv = d.dataset_view
    dv.load_dataset(root)
    shot(d, 'dataset')
    dv.begin_experiment('Signal baseline')
    for index, (title, view) in enumerate(d.stage_views):
        d.tabs.setCurrentIndex(index)
        show(d, 'tab' + str(index), 1040, 820)
    from piriview.ui.ai_experiment_partition import PartitionDialog
    d.tabs.setCurrentIndex(2)
    prep = d.preprocessing_view
    editor = prep.editor
    editor.advanced_button.click()
    editor.k.setValue(5)
    for variable, combo in editor.rows:
        if variable.kind == "segmentation":
            combo.setCurrentIndex(combo.findData("target"))
    settle()
    shot(editor, "roles")
    from PySide6.QtCore import QTimer

    def notice():
        for box in QApplication.topLevelWidgets():
            if isinstance(box, QMessageBox) and box.isVisible():
                print(box.text())
                shot(box, "notice")
                box.reject()

    timer = QTimer(d)
    timer.timeout.connect(notice)
    timer.start(300)
    editor.apply_button.click()
    settle()
    if "repeat" in sys.argv:
        d.hide()
        return
    shot(d, "applied")
    if prep.partition_button.isEnabled():
        part = PartitionDialog(prep)
        part.advanced_button.click()
        show(part, "partition", 880, 735)
        part.method.setCurrentIndex(2)
        shot(part, "custom")
        part.reject()
    prep.advanced_button.click()
    prep.details_button.click()
    shot(d, "normalize")
    d.tabs.setCurrentIndex(3)
    v = d.training_setup_view
    v.advanced_button.click()
    show(d, "train", 1000, 1010)
    if v.advanced.isVisible():
        shot(v.advanced, "parameters")
    d.tabs.setCurrentIndex(4)
    a = d.augmentation_view
    a.advanced.setChecked(True)
    show(d, "augment", 990, 975)
    a.mode.setCurrentIndex(a.mode.findData('custom'))
    for op in ('rotation', 'gaussian_noise'):
        a.operation_choice.setCurrentIndex(a.operation_choice.findData(op))
        a.add_operation()
    settle()
    shot(a.editor, 'recipe')
    a.revert()
    d.tabs.setCurrentIndex(5)
    shot(d, "plan")
    for i, key in [(6, "result"), (7, "candidate")]:
        d.tabs.setCurrentIndex(i)
        show(d, key, 1000, 675)
    d.tabs.setCurrentIndex(1)
    dv.clone_experiment("Second design")
    shot(d, "cloned")
    d.hide()


def design(w, registry, runtime):
    """Use real dialogs with illustrative, unsaved design metadata. No models are registered."""
    from piriview.ui.ai_models import WorkflowConfigureDialog
    from piriview.ai.contracts.package import PortKind, PortSpec, ChannelSpec, LabelSpec
    from piriview.ai.contracts.workflow import (WorkflowRevision, WorkflowNode, WorkflowEdge,
        WorkflowOutput, ParameterSpec, ComponentReference)
    from piriview.ui.ai_prediction import AIPredictionDialog
    from piriview.ui.ai_postprocessing import PostprocessingDialog
    from piriview.ai.postprocessing import PostprocessingRecipe, PostprocessingOperation
    from piriview.ui.external_nnunet import ExternalModelDialog

    d = AIPredictionDialog(runtime, registry, None, w.imaging, w, controller=w.controller,
                           workflow_registry=w.ai_palette.workflow_registry, guided=True)
    show(d, "prediction", 860, 565)
    d.advanced_toggle.click()
    show(d, "predictmore", 860, 840)
    d.close()
    b = ModelPackageBuilderDialog(registry, w)
    for i in range(1, b.tabs.count()):
        b.tabs.setCurrentIndex(i)
        show(b, "card"+str(i), 860, 760)
    b.close()
    paths = [Path('nnUNetTrainer__nnUNetPlans__'+s) for s in ('3d_fullres','2d')]
    d = ExternalModelDialog(paths, w)
    show(d, "external")
    d.reject()
    port = PortSpec('mask', PortKind.LABELMAP, True, 3,
                    labels=(LabelSpec(0, 'background'), LabelSpec(1, 'Core'), LabelSpec(2, 'Branch')))
    r = PostprocessingRecipe((PostprocessingOperation('mask', (1,)),))
    d = PostprocessingDialog([port], r, None, w)
    show(d, 'post')
    d.advanced.setChecked(True)
    d.operation.setCurrentIndex(d.operation.count()-1)
    shot(d, 'postmore')
    d.hide()
    image = PortSpec('ct', PortKind.IMAGE, True, 3, channels=(ChannelSpec('ct', 'CT', 'HU'),))
    outputs = (WorkflowOutput('region', PortKind.LABELMAP, True, 3, 'locate.mask'),
               WorkflowOutput('detail', PortKind.LABELMAP, True, 2, 'detail.mask'))
    def model(name):
        ref = ComponentReference('teaching.'+name, '1.0', 'segment', None)
        return WorkflowNode(name, 'model.infer', 1, ref, {})
    choose = WorkflowNode('select', 'geometry.select_label_slice', 1, None,
                          {'target_label':'$structure', 'slice_rule':'$rule'})
    rules = ('voxel_centroid_nearest_even', 'extent_midpoint_nearest_even')
    params = {'structure': ParameterSpec('enum', ('Core','Branch'), 'Core'),
              'rule': ParameterSpec('enum', rules, rules[0])}
    edges = (WorkflowEdge('input.ct','locate.ct'), WorkflowEdge('input.ct','select.image'),
             WorkflowEdge('locate.mask','select.labels'), WorkflowEdge('select.image','detail.ct'))
    plan = WorkflowRevision('shapes', 1, None, 'Teaching design · select a plane', (image,),
                            outputs, (model('locate'), choose, model('detail')), edges, params, {})
    dialog = WorkflowConfigureDialog(plan, w)
    show(dialog, 'workflow')
    dialog.editors['rule'][0].setCurrentIndex(1)
    dialog.name_edit.setText('Teaching design · extent midpoint')
    shot(dialog, 'revision')
    dialog.reject()



def run():
    kit = Path(sys.argv[1]).resolve()
    capture.output = Path(sys.argv[2]).resolve()
    capture.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        os.environ.update(HOME=work, XDG_CONFIG_HOME=work, XDG_DATA_HOME=work)
        app = QApplication.instance() or QApplication([])
        user = UserIdentity('local:device-tutorial', 'Practice')
        root = Path('Practice').resolve()
        registry = LocalModelRegistry(root)
        runtime = RuntimeJobService(root, user.user_id)
        w = MainWindow(user=user, ai_registry=registry, ai_runtime=runtime)
        w.controller.set_user_preferences(replace(w.controller.user_preferences(), theme='dark'))
        w.resize(1360, 900)
        w.show()
        settle()
        if 'design' in sys.argv:
            design(w, registry, runtime)
        if 'engine' in sys.argv:
            engine(w, registry, runtime, user.user_id)
        if 'study' in sys.argv:
            experiment(w, registry, runtime, cohort(w, kit, 'repeat' in sys.argv))
        runtime.shutdown()


if __name__ == '__main__':
    run()
