"""Small original-format synthetic lung result. No training or patient inputs."""
import json
from pathlib import Path

TRAINER = "nnUNetTrainer_100epochs"
DATASET = "Dataset101_SyntheticLungs"
PLANS = "nnUNetPlans_4GB"


def metadata():
    stock = "dynamic_network_architectures.architectures.unet.PlainConvUNet"
    arch = dict(network_class_name=stock, _kw_requires_import=["conv_op", "norm_op", "dropout_op", "nonlin"],
                arch_kwargs=dict(n_stages=3, features_per_stage=[4, 8, 16],
                                 conv_op="torch.nn.modules.conv.Conv2d", kernel_sizes=[[3, 3]]*3,
                                 strides=[[1, 1], [2, 2], [2, 2]], n_conv_per_stage=[1]*3,
                                 n_conv_per_stage_decoder=[1, 1], conv_bias=True,
                                 norm_op="torch.nn.modules.instancenorm.InstanceNorm2d",
                                 norm_op_kwargs=dict(eps=1e-5, affine=True), dropout_op=None,
                                 dropout_op_kwargs=None, nonlin="torch.nn.LeakyReLU", nonlin_kwargs=dict(inplace=True)))
    config = dict(architecture=arch, preprocessor_name="DefaultPreprocessor",
                  patch_size=[16, 16], spacing=[1., 1.], normalization_schemes=["NoNormalization"],
                  use_mask_for_norm=[False], batch_size=2)
    for suffix in ("data", "seg", "probabilities"):
        config["resampling_fn_"+suffix] = "resample_data_or_seg_to_shape"
        config["resampling_fn_"+suffix+"_kwargs"] = dict(is_seg=suffix == "seg", order=1, order_z=0, force_separate_z=False)
    plans = dict(plans_name=PLANS, dataset_name=DATASET, configurations={"2d": config},
                 image_reader_writer="SimpleITKIO", transpose_forward=[0, 2, 1], transpose_backward=[0, 2, 1],
                 foreground_intensity_properties_per_channel={"0": {}}, label_manager="LabelManager")
    dataset = dict(channel_names={"0": "CT"}, labels={"background": 0, "left": 1, "right": 2}, file_ending=".nii.gz")
    return plans, dataset


def folder(parent, standard=False):
    root = parent/DATASET/(TRAINER+"__"+PLANS+("__" if standard else "_")+"2d")
    (root/"fold_0").mkdir(parents=True)
    plans, dataset = metadata()
    for file, payload in (("plans.json", plans), ("dataset.json", dataset), ("dataset_fingerprint.json", {})):
        (root/file).write_text(json.dumps(payload))
    for name in ("best", "latest"):
        (root/"fold_0"/f"checkpoint_{name}.pth").write_bytes(b"opaque fixture "+name.encode())
    return root


if __name__ == "__main__":
    import sys
    import torch
    from nnunetv2.utilities.get_network_from_plans import get_network_from_plans

    root = folder(Path(sys.argv[1]))
    torch.manual_seed(101)
    plans, dataset = metadata()
    if "--reference-volume" in sys.argv[2:]:
        plans["configurations"]["2d"].update(patch_size=[512, 512], spacing=[.794922, .794922])
        (root/"plans.json").write_text(json.dumps(plans))
    arch = plans["configurations"]["2d"]["architecture"]
    network = get_network_from_plans(arch["network_class_name"], arch["arch_kwargs"], arch["_kw_requires_import"],
                                     1, 3, deep_supervision=True)
    torch.save(dict(trainer_name=TRAINER, current_epoch=52, inference_allowed_mirroring_axes=(0, 1),
                    init_args=dict(plans=plans, dataset_json=dataset, fold=0, configuration="2d", device=torch.device("cpu")),
                    network_weights=network.state_dict()), root/"fold_0"/"checkpoint_best.pth")


def register_synthetic(registry, result, choices, cancel_requested=lambda: False):
    from piriview.ai.external_nnunet import prepare_external

    candidate = prepare_external(registry, result, choices, cancel_requested)
    draft = candidate.draft(registry)
    draft["fields"].update(authors="Synthetic tester", intended_use="Synthetic research verification")
    return candidate.register(registry, draft, candidate.technical_metadata(), cancel_requested)
