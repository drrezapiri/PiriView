"""TRAIN APIs, lazily loaded so headless augmentation needs no dataset/UI stack."""

__all__ = [
    "ENGINE_ID",
    "LocalNNUNetEngine",
    "NNUNetTrainingSettings",
    "build_single_model_pipeline",
    "read_single_model_pipeline",
    "update_single_model_pipeline",
]


def __getattr__(name):
    if name in {"ENGINE_ID", "LocalNNUNetEngine"}:
        from . import local_engine

        return getattr(local_engine, name)
    if name in __all__:
        from . import pipeline

        return getattr(pipeline, name)
    raise AttributeError(name)
