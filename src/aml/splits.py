from pyspark.sql import functions as F

from aml.config import SPLIT


# Each split includes its start time and excludes its end time
def split_col(ts, cfg=SPLIT):
    return (
        F.when(ts < F.lit(cfg.train_end).cast("timestamp"), "train")
        .when(ts < F.lit(cfg.val_end).cast("timestamp"), "val")
        .otherwise("test")
    )


def is_tail_col(ts, cfg=SPLIT):
    return ts >= F.lit(cfg.main_period_end).cast("timestamp")
