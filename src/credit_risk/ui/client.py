"""The API as the review screen sees it: the screen never reads the database itself."""

import json
from collections.abc import Callable
from functools import lru_cache

import httpx

from credit_risk.config import settings


class ApiError(Exception):
    """A request the API refused, with its reason for the analyst, and the document it
    concerns when the API gives one (a file already uploaded)."""

    def __init__(self, message: str, document_id: int | None = None):
        super().__init__(message)
        self.document_id = document_id


class ApiUnreachable(ApiError):
    """The API is not started, or not ready yet."""


def error_of(response: httpx.Response) -> ApiError:
    try:
        detail = response.json().get("detail")
    except ValueError:  # a failure of the server itself is not written in JSON
        detail = None
    if isinstance(detail, dict):
        return ApiError(detail["message"], detail.get("document_id"))
    return ApiError(detail if isinstance(detail, str) else f"Error {response.status_code}")


class ApiClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.ConnectError as error:
            raise ApiUnreachable("The API does not answer: is it started?") from error
        if response.is_error:
            raise error_of(response)
        return response

    def documents(self) -> list[dict]:
        return self._call("GET", "/documents").json()

    def document(self, document_id: int) -> dict:
        return self._call("GET", f"/documents/{document_id}").json()

    def company(self, company_id: int) -> dict:
        """The documents of a company and its ratios over the years."""
        return self._call("GET", f"/companies/{company_id}").json()

    def metrics(self) -> dict:
        return self._call("GET", "/metrics").json()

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

    def place(self, document_id: int, number: int, answer: str) -> dict | None:
        """Where the amounts of an answer are printed on a notes page."""
        path = f"/documents/{document_id}/pages/{number}/place"
        return self._call("POST", path, json={"text": answer}).json()

    def delete(self, document_id: int) -> None:
        self._call("DELETE", f"/documents/{document_id}")

    def ratios(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/ratios").json()

    def accept(self, value_id: int) -> dict:
        return self._call("POST", f"/values/{value_id}/accept").json()

    def summary(self, document_id: int, language: str) -> dict:
        """A summary draft of the local LLM: it can take a few minutes on a small GPU."""
        path = f"/documents/{document_id}/summary"
        return self._call("POST", path, params={"language": language}).json()

    def ask(
        self,
        document_id: int,
        question: str,
        language: str,
        notes_only: bool = False,
        follow: Callable[[str], None] = lambda step: None,
    ) -> dict:
        """The agent's answer; `follow` is told each of its steps meanwhile."""
        body = {"question": question, "language": language, "notes_only": notes_only}
        path = f"/documents/{document_id}/questions/followed"
        with self.http.stream("POST", path, json=body) as response:
            if response.is_error:
                response.read()
                raise error_of(response)
            for line in response.iter_lines():
                told = json.loads(line)
                if "step" in told:
                    follow(told["step"])
                elif "error" in told:
                    raise ApiError(told["error"])
                else:
                    return told["answer"]
        raise ApiError("The API stopped before the answer.")

    def create_report(
        self,
        document_id: int,
        language: str,
        summary: str | None,
        summary_by: str,
        model: str | None = None,
    ) -> dict:
        body = {"language": language, "summary": summary, "summary_by": summary_by, "model": model}
        return self._call("POST", f"/documents/{document_id}/reports", json=body).json()

    def reports(self, document_id: int) -> list[dict]:
        return self._call("GET", f"/documents/{document_id}/reports").json()

    def report_file(self, report_id: int) -> bytes:
        return self._call("GET", f"/reports/{report_id}/file").content

    def correct_table(self, document_id: int, page: int, table: int, cells: list[dict]) -> None:
        """Save the cells of a statement table the analyst corrected."""
        path = f"/documents/{document_id}/pages/{page}/tables/{table}"
        self._call("PUT", path, json={"cells": cells})

    def accept_page(self, document_id: int, page: int) -> int:
        """Accept every figure read on a page; return how many."""
        response = self._call("POST", f"/documents/{document_id}/pages/{page}/accept")
        return response.json()["accepted"]

    def choose(
        self,
        document_id: int,
        field: str,
        period_end: str,
        page: int,
        table: int,
        row: int,
        column: int,
    ) -> dict:
        """Take a table cell as the figure of a field for a period."""
        body = {
            "field": field,
            "period_end": period_end,
            "page_number": page,
            "table": table,
            "row": row,
            "column": column,
        }
        return self._call("PUT", f"/documents/{document_id}/figures", json=body).json()


@lru_cache  # one connection kept open, not one for each click
def make_client() -> ApiClient:
    # Waiting for an answer can take minutes: the local LLM writes the report summary.
    return ApiClient(httpx.Client(base_url=settings.api_url, timeout=httpx.Timeout(60, read=600)))
