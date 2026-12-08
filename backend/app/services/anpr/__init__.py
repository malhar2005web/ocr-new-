"""Isolated Vehicle ANPR module (YOLO26n-OBB + OpenCV + RapidOCR + Gemini fallback)."""

from app.services.anpr.service import anpr_service

__all__ = ["anpr_service"]
