"""Uvicorn 原生应用入口；仅选择完整配置并装配应用。"""

from app.application import create_app
from app.config import get_settings

app = create_app(get_settings())
