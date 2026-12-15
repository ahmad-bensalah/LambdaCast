# Platform models

The gateway mounts this folder at `/app/models` and loads the `.pkl` files in it.
The files are not stored here twice: they are the models trained in
[`research/timeseries-fss`](../../research/timeseries-fss), and `*.pkl` is
git-ignored in this folder.

Copy them in before starting the stack, from the repository root:

```bash
cp research/timeseries-fss/models/arx_model_unfiltered.pkl  platform/models/
cp research/timeseries-fss/models/armax_model_filtered.pkl  platform/models/
cp research/timeseries-fss/models/ar_model.pkl              platform/models/
cp research/timeseries-fss/models/arx_model.pkl             platform/models/arxfss.pkl
```

`sarimax_model_unfiltered.pkl` is produced by
`research/timeseries-fss/notebooks/8_SARIMAX_unfiltered.ipynb` and is not in the
repository. Run that notebook and copy the result here to enable the SARIMAX model.

| File | Model ID in the API | Source |
|---|---|---|
| `arx_model_unfiltered.pkl` | `arx_model_unfiltered` | `research/timeseries-fss/models/arx_model_unfiltered.pkl` |
| `armax_model_filtered.pkl` | `armax_model_filtered` | `research/timeseries-fss/models/armax_model_filtered.pkl` |
| `arxfss.pkl` | `arxfss` | `research/timeseries-fss/models/arx_model.pkl` |
| `ar_model.pkl` | `ar_model` (disabled in `disabled_models.json`) | `research/timeseries-fss/models/ar_model.pkl` |
| `sarimax_model_unfiltered.pkl` | `sarimax_model_unfiltered` | notebook 8 output |

`6_ARX.ipynb` is an ARX training notebook kept with the platform.
