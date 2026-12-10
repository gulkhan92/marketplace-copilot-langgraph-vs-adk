"""Shared settings and helpers for the data scripts."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    import psycopg

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw" / "olist"
SAMPLE_DIR = DATA_DIR / "sample"
PROCESSED_DIR = DATA_DIR / "processed"

# Original file name -> raw table name.
OLIST_FILES: dict[str, str] = {
    "olist_customers_dataset.csv": "customers",
    "olist_geolocation_dataset.csv": "geolocation",
    "olist_order_items_dataset.csv": "order_items",
    "olist_order_payments_dataset.csv": "order_payments",
    "olist_order_reviews_dataset.csv": "order_reviews",
    "olist_orders_dataset.csv": "orders",
    "olist_products_dataset.csv": "products",
    "olist_sellers_dataset.csv": "sellers",
    "product_category_name_translation.csv": "category_translation",
}


class Settings(BaseSettings):
    """Environment configuration. See .env.example for every variable."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", case_sensitive=False
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "marketplace"
    app_owner_password: str = ""
    app_user_password: str = ""
    app_full_password: str = ""
    agent_ro_password: str = ""
    kaggle_dataset: str = "olistbr/brazilian-ecommerce"
    embedding_model: str = "BAAI/bge-m3"
    embedding_batch_size: int = 32
    sentiment_model: str = "lxyuan/distilbert-base-multilingual-cased-sentiments-student"
    topic_clusters: int = 20
    llm_base_url: str = "http://localhost:8000/v1"
    llm_model: str = ""

    def owner_dsn(self) -> str:
        return (
            f"postgresql://app_owner:{self.app_owner_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


def connect() -> psycopg.Connection:
    """Open a connection as the schema owner role."""
    import psycopg

    return psycopg.connect(Settings().owner_dsn())
