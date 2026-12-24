"""The API as the review screen sees it: the screen never reads the database itself."""

from datetime import date

import httpx

from credit_risk.config import settings


class ApiError(Exception):
    """A request the API refused, with its reason for the analyst, and the document it
    concerns when the API gives one (a file already uploaded)."""

    def __init__(self, message: str, document_id: int | None = None):
        super().__init__(message)
        self.document_id = document_id


class ApiClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        response = self.http.request(method, path, **kwargs)
        if response.is_error:
            detail = response.json().get("detail") if response.content else None
            if isinstance(detail, dict):
                raise ApiError(detail["message"], detail.get("document_id"))
            raise ApiError(detail if isinstance(detail, str) else f"Error {response.status_code}")
        return response

    def documents(self) -> list[dict]:
        return self._call("GET", "/documents").json()

    def document(self, document_id: int) -> dict:
        return self._call("GET", f"/documents/{document_id}").json()

    def values(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/values").json()

    def pages(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/pages").json()

    def page(self, document_id: int, number: int) -> dict:
        return self._call("GET", f"/documents/{document_id}/pages/{number}").json()

    def statements(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/statements").json()

    def upload(self, name: str, content: bytes) -> int:
        files = {"file": (name, content, "application/pdf")}
        return self._call("POST", "/documents", files=files).json()["document_id"]

    def file(self, document_id: int) -> bytes:
        """The PDF as uploaded."""
        return self._call("GET", f"/documents/{document_id}/file").content

    def page_image(self, document_id: int, number: int, scale: float) -> bytes:
        path = f"/documents/{document_id}/pages/{number}/image"
        return self._call("GET", path, params={"scale": scale}).content

    def correct(self, value_id: int, value: str, reason: str) -> dict:
        body = {"value": value, "reason": reason}
        return self._call("PATCH", f"/values/{value_id}", json=body).json()

    def add_value(
        self, document_id: int, field: str, period_end: date, value: str, page: int, reason: str
    ) -> dict:
        body = {
            "field": field,
            "period_end": period_end.isoformat(),
            "value": value,
            "page_number": page,
            "reason": reason,
        }
        return self._call("POST", f"/documents/{document_id}/values", json=body).json()

    def delete(self, document_id: int) -> None:
        self._call("DELETE", f"/documents/{document_id}")

    def validate(self, document_id: int) -> dict:
        return self._call("POST", f"/documents/{document_id}/validate").json()

    def ratios(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/ratios").json()

    def decide(self, ratio_id: int, decision: str, reason: str | None = None) -> dict:
        body = {"decision": decision, "reason": reason}
        return self._call("POST", f"/ratios/{ratio_id}/decision", json=body).json()


def make_client() -> ApiClient:
    return ApiClient(httpx.Client(base_url=settings.api_url, timeout=60))
