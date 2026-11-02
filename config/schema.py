"""OpenAPI schema customisation — groups /api/docs/ into one section per topic."""

from drf_spectacular.openapi import AutoSchema

API_PREFIX = "/api/v1/"


class TaggedAutoSchema(AutoSchema):
    """
    Tag each operation by its URL so Swagger shows one section per topic:
      /api/v1/donations/...          → "donations"
      /api/v1/admin/donations/...    → "admin: donations"
      /api/v1/admin/content/hero/... → "admin: content/hero"
    An explicit @extend_schema(tags=...) on a view still wins.
    """

    def get_tags(self):
        path = self.path
        if not path.startswith(API_PREFIX):
            return super().get_tags()
        parts = [p for p in path[len(API_PREFIX):].split("/") if p and not p.startswith("{")]
        if not parts:
            return super().get_tags()
        if parts[0] == "admin" and len(parts) > 1:
            if parts[1] == "content" and len(parts) > 2:
                return [f"admin: content/{parts[2]}"]
            return [f"admin: {parts[1]}"]
        return [parts[0]]
