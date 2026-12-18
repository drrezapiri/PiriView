# 142.1   Register a completed model

**Tutorial 17 · From training to a local predictor.** Use a completed compatible experiment with its original workspace. The teaching archive has no trained model. Follow the controls with a pending study to see the prerequisites.

![Figure 458. Explanatory diagram. Save a portable copy for transfer. Direct registration can go from the candidate to the library without that extra copy.](../assets/manual/a-models.png)

1. In **AI Experiment → Models** choose the [deployment](aideploy.md). Review the saved postprocessing. Check that the input and label definitions describe your intended prediction.
2. Open **Complete registry**. Review the sections on the next page. Enter at least name, version, authors and intended use. Keep the experiment’s suggested name only if it is meaningful and shareable.
3. Return to **Models**. Read **Details** and select **Add to AI Models**. Open **AI Models…** and select the new version. Expect an independent managed copy for this profile.

If the same authored name and version already exist, inspect the existing entry before assigning a genuinely new version. If finalization fails with **This bounded adapter expects one required scalar image channel with matching dimensions**, review the actual training inputs. A multichannel experiment can be valid for training yet ineligible for this deployment. Never remove channels from its manifest to bypass that restriction.

[Order operations and read paired results](aipostcompare.md) · [Complete the fourteen registry sections](aicard.md)
