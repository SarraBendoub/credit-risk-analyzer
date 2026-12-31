"""Application settings, read from environment variables or a .env file."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CREDIT_RISK_")

    database_url: str = "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk"
    ollama_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b"
    # Maps unknown row labels; chosen by evaluation/compare_label_models.py (see MLflow).
    label_model: str = "qwen3:4b"
    # Writes the report summary; chosen by evaluation/evaluate_report_summary.py (MLflow).
    summary_model: str = "qwen3:4b"
    # Answers the analyst's questions; chosen by evaluation/evaluate_agent.py (MLflow).
    agent_model: str = "qwen3:4b-instruct-2507-q4_K_M"
    # Embeds the notes; chosen by evaluation/evaluate_notes_search.py (see MLflow).
    embedding_model: str = "bge-m3"
    storage_dir: str = "storage"
    # Where the review screen reaches the API.
    # Not "localhost": Windows tries IPv6 first and loses two seconds on each connection.
    api_url: str = "http://127.0.0.1:8000"
    # Language the review screen opens in; the analyst can switch it at the top.
    ui_language: Literal["en", "fr"] = "en"
    mlflow_tracking_uri: str = "http://localhost:5000"
    # OCR engine for scanned pages; RapidOCR comes with Docling, the others need installing.
    ocr_engine: Literal["rapidocr", "easyocr", "tesseract"] = "rapidocr"


settings = Settings()
