# Research

Notebook pipelines that study the data and train the forecasting models used by
the [platform](../platform) and the [agent](../agent). Each folder is its own
`uv` project with its own README; run the notebooks in their numbered order.

| Module | Site and data | Approach | Best result reported |
|---|---|---|---|
| [`timeseries-plant/`](timeseries-plant) | Solar plant inverter export, Sfax (French sensor labels), May 2024 to Jan 2026 | AR, ARX, ARMAX on `DC` power, daylight filter + KNN imputation | see its README |
| [`timeseries-fss/`](timeseries-fss) | Faculty of Sciences Sfax rooftop PV, weather and air quality | AR, ARX, ARMAX, SARIMAX, filtered vs. unfiltered, model comparison | AR (unfiltered), test R² 0.973 |
| [`ml-xgboost-fss/`](ml-xgboost-fss) | Faculty of Sciences Sfax, two panels PV1 / PV2, Jan to Aug 2026 | One shared XGBoost model with a panel flag | PV2 R² 0.966, PV1 R² 0.964 (daylight) |

Raw data is not stored in the repository. Each README says which file to drop
in before running notebook 1.
