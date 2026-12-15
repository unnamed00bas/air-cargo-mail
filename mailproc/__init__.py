"""Прототип автоматического разбора входящей почты: заявки на грузовые авиаперевозки."""
from .models import Category, Email, ExtractionResult
from .pipeline import Pipeline

__all__ = ["Category", "Email", "ExtractionResult", "Pipeline"]
__version__ = "0.1.0"
