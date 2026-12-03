from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectConfig:
    catalog: str = "workspace"

    # Schemas for raw files, each medallion layer, and ML outputs
    raw_schema: str = "aml_raw"
    bronze_schema: str = "aml_bronze"
    silver_schema: str = "aml_silver"
    gold_schema: str = "aml_gold"
    ml_schema: str = "aml_ml"
    eval_schema: str = "aml_eval"

    # Volume holding the uploaded CSV files
    landing_volume: str = "landing"

    # IBM dataset variant (HI-Small, HI-Medium, HI-Large, LI-Small, ...)
    ibm_variant: str = "HI-Small"

    @property
    def schemas(self) -> list[str]:
        return [
            self.raw_schema,
            self.bronze_schema,
            self.silver_schema,
            self.gold_schema,
            self.ml_schema,
            self.eval_schema,
        ]

    def table(self, schema: str, name: str) -> str:
        return f"{self.catalog}.{schema}.{name}"

    @property
    def landing_path(self) -> str:
        return f"/Volumes/{self.catalog}/{self.raw_schema}/{self.landing_volume}"

    @property
    def ibm_dir(self) -> str:
        return f"{self.landing_path}/ibm"

    @property
    def ibm_trans_path(self) -> str:
        return f"{self.ibm_dir}/{self.ibm_variant}_Trans.csv"

    @property
    def ibm_patterns_path(self) -> str:
        return f"{self.ibm_dir}/{self.ibm_variant}_Patterns.txt"

    @property
    def ibm_accounts_path(self) -> str:
        return f"{self.ibm_dir}/{self.ibm_variant}_accounts.csv"


@dataclass(frozen=True)
class SplitConfig:
    # 60/20/20 split of the transactions sorted by timestamp (HI-Small only)
    train_end: str = "2022-09-06 13:36:00"
    val_end: str = "2022-09-08 16:12:00"

    # Normal activity stops after 2022-09-10; later rows are mostly laundering
    main_period_end: str = "2022-09-11 00:00:00"

    # First full day in the test split, for daily alert budgets
    test_full_days_start: str = "2022-09-09 00:00:00"


CONFIG = ProjectConfig()
SPLIT = SplitConfig()
