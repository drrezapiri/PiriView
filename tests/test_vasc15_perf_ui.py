"""The actual PERF-A worker/settle workflow with a segmentation present."""
from test_import_ui import app as app, viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene
from test_vasc15_ui import segmented_scene as segmented_scene, assert_pixmap


def test_segmented_interactive_preview_and_automatic_full_quality(segmented_scene,app):
    from test_vasc13_ui import test_preview_actual_surface_measurements_blocked_and_final_automatic
    w,ui,cpr,path,item=segmented_scene
    test_preview_actual_surface_measurements_blocked_and_final_automatic((w,ui,cpr,path),app)
    assert cpr.adapters[0].segmentation_layers(cpr.results[0])
    assert_pixmap(w,cpr,0)
    assert w.controller.segmentation.get(item.segmentation_id).values is item.values
