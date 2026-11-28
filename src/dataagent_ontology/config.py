"""Centralized configuration loaded from .env for PG, Neo4j, and DeepSeek."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ONTOLOGY_DIR = PROJECT_ROOT / "ontology"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM & Embedding (Zhipu GLM / OpenAI-compatible)
    llm_api_key: str = ""
    llm_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    llm_model: str = "glm-4-plus"
    llm_temperature: float = 0.0
    embedding_model: str = "embedding-3"
    embedding_dimensions: int = 512

    # PostgreSQL (pgvector)
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "dataagent_ontology"
    postgres_user: str = "dao_user"
    postgres_password: str = "dao_password"

    # Neo4j Community
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "dao_neo4j_password"

    # Real-Time Streaming (Redpanda Kafka-compatible + Flink)
    kafka_bootstrap_servers: str = "localhost:19092"
    kafka_telemetry_topic: str = "factory.telemetry"
    kafka_alerts_topic: str = "factory.alerts"
    flink_ui_url: str = "http://localhost:8081"

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


def get_settings() -> Settings:
    return Settings()
