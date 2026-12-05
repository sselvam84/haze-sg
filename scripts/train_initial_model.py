"""One-shot: fit fire models + PSI model on all stored data, print diagnostics, save artifacts."""
import logging

from backend.data_collection.feature_engineering import build_feature_matrix
from backend.models import arimax_model, fire_model
from backend.scheduler import PSI_WINDOW_DAYS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def main():
    models = fire_model.fit_all()
    for region, res in models.items():
        log.info("Fire model %s:\n%s", region, res.params.round(3).to_string())
    fire_model.save(models)
    fc = fire_model.forecast_all(models)
    log.info("7-day fire forecast (FRP, MW):\n%s",
             fc.pivot(index="date", columns="region", values="frp_forecast").round(0).to_string())

    frp_fc = fc.pivot(index="date", columns="region", values="frp_forecast")
    df = build_feature_matrix(region="national", frp_override=frp_fc)
    log.info("PSI feature matrix shape=%s PSI non-null=%d", df.shape, df["psi_24h"].notna().sum())
    result = arimax_model.fit(df, window_days=PSI_WINDOW_DAYS)
    log.info("PSI params:\n%s", result.params.round(4).to_string())
    log.info("In-sample metrics: %s", arimax_model.evaluate_in_sample(result))
    fcst = arimax_model.forecast(result, arimax_model.future_exog(df, 72))
    log.info("72h PSI forecast (every 6h):\n%s", fcst.iloc[::6].round(1).to_string())
    log.info("Saved %s", arimax_model.save(result))


if __name__ == "__main__":
    main()
