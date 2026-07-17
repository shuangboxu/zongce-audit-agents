from __future__ import annotations

from flask import Flask, g, jsonify, request

from .api.v1.routes import api_v1
from .core.config import Settings
from .core.errors import ApiError, api_error_response
from .core.request_id import get_or_create_request_id


def create_app(config: dict | None = None) -> Flask:
    """创建无状态 API 应用，路由只负责协议转换。"""
    settings = Settings.from_environment()
    app = Flask(__name__)
    app.config.from_mapping(settings.as_flask_config())
    if config:
        app.config.update(config)

    @app.before_request
    def assign_request_id() -> None:
        # 每个请求都分配安全的追踪 ID，日志中不记录上传内容或文件名。
        g.request_id = get_or_create_request_id(request.headers.get("X-Request-Id"))

    @app.after_request
    def add_safety_headers(response):
        response.headers["X-Request-Id"] = g.request_id
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        return api_error_response(error, g.request_id)

    @app.errorhandler(413)
    def handle_too_large(_error):
        return api_error_response(
            ApiError(413, "UPLOAD_TOO_LARGE", "上传文件超过大小限制。"),
            g.request_id,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        app.logger.exception("api_request_failed request_id=%s type=%s", g.request_id, type(error).__name__)
        return api_error_response(ApiError(500, "INTERNAL_ERROR", "服务器处理请求时发生错误。"), g.request_id)

    app.register_blueprint(api_v1, url_prefix="/api/v1")

    @app.get("/healthz")
    def healthz_alias():
        return jsonify({"status": "ok", "request_id": g.request_id})

    return app
