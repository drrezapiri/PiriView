"""Rendered PET/CT gates: transformed sources, shared cuts, CT crop and depth."""
from dataclasses import replace
import numpy as np
from piriview.three_d.models import SceneState, SceneData, SceneImage, SceneLabel, SceneFusion


def fusion_phantom():
    shape=(25,31,37); mask=np.zeros(shape,np.uint8);mask[4:21,5:25,6:30]=7
    ct=np.where(mask,1000.,-1000.).astype(np.float32)
    a=np.array([[0.,-.8,.15,120.],[-.7,0.,.1,80.],[0.,0.,2.5,-140.],[0.,0.,0.,1.]])
    pet=np.zeros((18,20,22),np.float32);pet[4:14,4:16,4:18]=8
    b=a@np.array([[1.5,0,0,2],[0,1.4,0,2],[0,0,1.3,1],[0,0,0,1]])
    fusion=SceneFusion('fusion:phantom','Synthetic PET/CT','ct',SceneImage('pet','PET',pet,b),'counts',0.,8.,'Hot')
    state=SceneState('mask',(),'image','ct',cut_index=12,cut_visible=False,clip_enabled=False,
        volume_visible=True,volume_preset='bone',volume_opacity=1.,fusion_id=fusion.fusion_id,
        pet_visible=True,pet_opacity=0.)
    return SceneData(state,'PET/CT phantom',mask,a,(SceneLabel(7,'Block',(255,255,255)),),
                     ct,a,'ct','CT',available_fusions=(fusion,))


def check_fusion(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import PatientScene
    data=fusion_phantom();state=data.state
    window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(300,300)
    scene=PatientScene(window,data);scene.fit((0,0,1));checks={}
    def pixels(s,name=None):
        scene.set_state(s);image=scene.capture()
        if name: Image.fromarray(image).save(output/(name+'.png'))
        return image
    def overlap(a,b):
        a,b=a.max(2)>35,b.max(2)>35
        return bool((a|b).sum()>500 and (a&b).sum()/max(1,(a|b).sum())>.9)
    try:
        multi=pixels(state,'fusion_ct_affine')
        direct=pixels(replace(state,pet_visible=False))
        checks['fusion_ct_full_affine']=overlap(multi,direct)
        pet=replace(state,volume_opacity=0.,pet_opacity=.6)
        checks['fusion_pet_full_affine']=overlap(pixels(pet,'fusion_pet_affine'),pixels(replace(pet,volume_visible=False)))
        crop=replace(state,crop_enabled=True,crop_bounds=(0,.4,0,1,0,1))
        checks['fusion_ct_native_crop']=overlap(pixels(crop,'fusion_ct_crop'),pixels(replace(crop,pet_visible=False)))
        checks['fusion_crop_retains_pet']=bool(np.abs(pixels(pet).astype(float)-pixels(replace(pet,crop_enabled=True,crop_bounds=crop.crop_bounds))).mean()<.1)
        for side in (True,False):
            cut=replace(state,clip_enabled=True,cut_oblique=True,cut_tilt=(27.,-19.),cut_offset=1.5,keep_positive=side)
            checks[f'fusion_ct_oblique_side_{side}']=overlap(pixels(cut),pixels(replace(cut,pet_visible=False)))
            cut=replace(cut,volume_opacity=0.,pet_opacity=.6)
            checks[f'fusion_pet_oblique_side_{side}']=overlap(pixels(cut),pixels(replace(cut,volume_visible=False)))
        cap=replace(state,volume_visible=False,pet_visible=False,cut_visible=True,cap_mode='full',
                    pet_plane=True,pet_opacity=1.,window_center=2000.,window_width=100.)
        blended=pixels(cap,'fusion_opaque_face');ct=pixels(replace(cap,pet_plane=False))
        checks['fusion_cut_face_pet_blend']=bool(np.abs(blended.astype(float)-ct).sum()>10000)
        checks['fusion_cut_face_opaque']=bool(scene.plane.GetForceOpaque() and scene.plane.GetProperty().GetOpacity()==1.)
    finally: scene.close()
    # Front/back ordering: the near CT slab must occlude PET behind it; reversed
    # camera sees the PET slab in front. Same rays, independent analytic depths.
    mask=np.zeros((25,25,25),np.uint8)
    ct=np.full(mask.shape,-1000.,np.float32);ct[4:10,5:20,5:20]=1000.
    pet=np.zeros(mask.shape,np.float32);pet[14:20,5:20,5:20]=3.
    affine=np.eye(4);affine[:3,3]=(-12.,-12.,-12.)
    fusion=SceneFusion('fusion:depth','Depth','ct',SceneImage('pet','PET',pet,affine),'counts',0,8,'Hot')
    state=replace(state,segmentation_id=None,cap_mode='full',pet_opacity=1.)
    data=SceneData(state,'Depth',mask,affine,(),ct,affine,'ct','CT',available_fusions=(fusion,))
    state=replace(state,fusion_id=fusion.fusion_id);data=replace(data,state=state)
    window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(220,220)
    scene=PatientScene(window,data)
    try:
        scene.fit((0,0,1));front=scene.capture();Image.fromarray(front).save(output/'fusion_pet_front.png')
        scene.fit((0,0,-1));back=scene.capture();Image.fromarray(back).save(output/'fusion_ct_front.png')
        a,b=front[105:115,105:115].mean((0,1)),back[105:115,105:115].mean((0,1))
        checks['fusion_simultaneous_front_back_depth']=bool(a[0]>a[1]*2 and b[1]>b[0]*.7 and b[2]>50)
    finally:scene.close()
    return checks
