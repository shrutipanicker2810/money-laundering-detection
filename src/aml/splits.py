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


# A day-level result (alert or account-day label) is raised at the end of its day, so it takes
# the split of that moment: train up to Sep 5, val Sep 6-7, test from Sep 8
def day_split_col(day, cfg=SPLIT):
    return split_col(F.date_add(day, 1).cast("timestamp"), cfg)
