from __future__ import annotations

import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Mapping

from byteship import ByteshipClient, ByteshipError, Visibility


class ByteshipPythonSDKTests(unittest.TestCase):
    def test_upload_creates_puts_and_completes(self) -> None:
        storage_requests: list[dict[str, Any]] = []

        def handle_storage(handler: BaseHTTPRequestHandler) -> None:
            self.assertEqual(handler.command, "PUT")
            self.assertEqual(handler.headers.get("content-type"), "text/plain")
            self.assertEqual(handler.headers.get("user-agent"), "byteship-python/0.1.0")
            body = handler.rfile.read(int(handler.headers["content-length"]))
            storage_requests.append({"body": body})
            write_json(handler, 200, {})

        with running_server(handle_storage) as storage:

            def handle_api(handler: BaseHTTPRequestHandler) -> None:
                self.assertEqual(
                    handler.headers.get("authorization"),
                    "Bearer bs_test_key",
                )
                self.assertEqual(
                    handler.headers.get("user-agent"),
                    "byteship-python/0.1.0",
                )

                if handler.command == "PUT" and handler.path == "/v1/files/uploads/note.txt":
                    payload = read_json(handler)
                    self.assertEqual(payload["byteSize"], len(b"hello byteship"))
                    self.assertEqual(payload["contentType"], "text/plain")
                    self.assertNotIn("filename", payload)
                    self.assertNotIn("folder", payload)
                    self.assertEqual(payload["visibility"], "public")
                    write_json(
                        handler,
                        201,
                        {
                            "file": {
                                "id": "file_123",
                                "path": "uploads/note.txt",
                                "status": "pending",
                                "url": "https://cdn.byteship.cloud/f/p_x7K9mQ/uploads/note.txt",
                            },
                            "upload": {
                                "expiresAt": "2026-05-06T12:00:00Z",
                                "fileId": "file_123",
                                "headers": {"content-type": "text/plain"},
                                "id": "upload_123",
                                "key": "project/uploads/file_123-note.txt",
                                "method": "single",
                                "url": storage.url,
                            },
                        },
                    )
                    return

                if (
                    handler.command == "POST"
                    and handler.path == "/v1/uploads/upload_123/complete"
                ):
                    payload = read_json(handler)
                    self.assertEqual(payload["fileId"], "file_123")
                    self.assertEqual(payload["key"], "project/uploads/file_123-note.txt")
                    write_json(
                        handler,
                        200,
                        {
                            "file": {
                                "byteSize": len(b"hello byteship"),
                                "etag": "etag_123",
                                "filename": "note.txt",
                                "id": "file_123",
                                "path": "uploads/note.txt",
                                "status": "ready",
                                "url": "https://cdn.byteship.cloud/f/p_x7K9mQ/uploads/note.txt",
                                "visibility": "public",
                            },
                            "upload": {
                                "id": "upload_123",
                                "status": "completed",
                            },
                        },
                    )
                    return

                handler.send_error(404)

            with running_server(handle_api) as api:
                client = ByteshipClient(api_key="bs_test_key", base_url=api.url)
                progress = []
                uploaded = client.upload(
                    io.BytesIO(b"hello byteship"),
                    filename="note.txt",
                    content_type="text/plain",
                    path="uploads/note.txt",
                    visibility=Visibility.PUBLIC,
                    on_progress=progress.append,
                )

        self.assertEqual(uploaded.id, "file_123")
        self.assertEqual(uploaded.status.value, "ready")
        self.assertEqual(storage_requests, [{"body": b"hello byteship"}])
        self.assertTrue(progress)
        self.assertEqual(progress[-1].percent, 100)

    def test_resource_methods(self) -> None:
        def handle_api(handler: BaseHTTPRequestHandler) -> None:
            if handler.command == "POST" and handler.path == "/v1/upload-tokens":
                write_json(
                    handler,
                    201,
                    {
                        "uploadToken": {
                            "expiresAt": "2026-05-06T12:15:00Z",
                            "token": "bsut_test",
                        }
                    },
                )
                return

            if handler.command == "GET" and handler.path == "/v1/files/uploads/note.txt":
                write_json(
                    handler,
                    200,
                    {
                        "file": {
                            "byteSize": 14,
                            "contentType": "text/plain",
                            "createdAt": "2026-05-06T12:00:00Z",
                            "filename": "note.txt",
                            "id": "file_123",
                            "metadata": {"folder": "uploads"},
                            "path": "uploads/note.txt",
                            "status": "ready",
                            "url": None,
                            "visibility": "private",
                        }
                    },
                )
                return

            if (
                handler.command == "POST"
                and handler.path == "/v1/files/uploads/note.txt/signed-url"
            ):
                write_json(
                    handler,
                    200,
                    {
                        "signedUrl": {
                            "expiresAt": "2026-05-06T12:15:00Z",
                            "fileId": "file_123",
                            "path": "uploads/note.txt",
                            "url": "https://cdn.byteship.cloud/f/p_x7K9mQ/uploads/note.txt?token=test",
                        }
                    },
                )
                return

            if handler.command == "DELETE" and handler.path == "/v1/files/uploads/note.txt":
                write_json(
                    handler,
                    200,
                    {
                        "file": {
                            "id": "file_123",
                            "path": "uploads/note.txt",
                            "status": "deleted",
                        }
                    },
                )
                return

            handler.send_error(404)

        with running_server(handle_api) as api:
            client = ByteshipClient(api_key="bs_test_key", base_url=api.url)
            token = client.create_upload_token(folder="uploads")
            file = client.get_file("uploads/note.txt")
            signed = client.create_signed_url("uploads/note.txt", expires_in_seconds=900)
            deleted = client.delete_file("uploads/note.txt")

        self.assertEqual(token.upload_token.token, "bsut_test")
        self.assertEqual(file.file.visibility, Visibility.PRIVATE)
        self.assertEqual(signed.signed_url.file_id, "file_123")
        self.assertEqual(signed.signed_url.path, "uploads/note.txt")
        self.assertEqual(deleted.file.path, "uploads/note.txt")
        self.assertEqual(deleted.file.status.value, "deleted")

    def test_api_error_includes_code_status_and_details(self) -> None:
        def handle_api(handler: BaseHTTPRequestHandler) -> None:
            write_json(
                handler,
                413,
                {"error": "upload_too_large", "maxUploadBytes": 1024},
            )

        with running_server(handle_api) as api:
            client = ByteshipClient(api_key="bs_test_key", base_url=api.url)
            with self.assertRaises(ByteshipError) as raised:
                client.create_upload(
                    byte_size=2048,
                    content_type="text/plain",
                    filename="note.txt",
                )

        self.assertEqual(raised.exception.code, "upload_too_large")
        self.assertEqual(raised.exception.status, 413)
        self.assertEqual(raised.exception.details["maxUploadBytes"], 1024)

    def test_upload_many_collects_success_and_failure(self) -> None:
        seen_paths = {}

        class FakeClient(ByteshipClient):
            def __init__(self) -> None:
                pass

            def upload(self, file: io.BytesIO, **kwargs: Any):  # type: ignore[override]
                seen_paths[kwargs["filename"]] = kwargs.get("path")
                if kwargs["filename"] == "bad.txt":
                    raise ByteshipError("upload_failed", "Upload failed")
                return type(
                    "Uploaded",
                    (),
                    {
                        "byte_size": 2,
                        "etag": None,
                        "filename": kwargs["filename"],
                        "id": kwargs["filename"],
                        "path": kwargs["filename"],
                        "status": "ready",
                        "url": None,
                        "visibility": Visibility.PUBLIC,
                    },
                )()

        client = FakeClient()
        results = client.upload_many(
            [
                byteship_input(b"ok", "ok.txt"),
                byteship_input(b"no", "bad.txt"),
            ],
            concurrency=2,
            path_prefix="gallery",
            visibility=Visibility.PUBLIC,
        )

        self.assertEqual([result.status for result in results], ["fulfilled", "rejected"])
        self.assertEqual(results[0].file.id, "ok.txt")
        self.assertIsInstance(results[1].error, ByteshipError)
        self.assertEqual(
            seen_paths,
            {"bad.txt": "gallery/bad.txt", "ok.txt": "gallery/ok.txt"},
        )


def byteship_input(content: bytes, filename: str):
    from byteship import UploadInput

    return UploadInput(
        file=io.BytesIO(content),
        filename=filename,
        content_type="text/plain",
    )


class RunningServer:
    def __init__(self, handler_fn) -> None:
        self._handler_fn = handler_fn
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self._thread = threading.Thread(target=self._server.serve_forever)
        self._thread.daemon = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def _handler_class(self):
        handler_fn = self._handler_fn

        class Handler(BaseHTTPRequestHandler):
            def do_DELETE(self) -> None:
                handler_fn(self)

            def do_GET(self) -> None:
                handler_fn(self)

            def do_POST(self) -> None:
                handler_fn(self)

            def do_PUT(self) -> None:
                handler_fn(self)

            def log_message(self, format: str, *args: Any) -> None:
                return

        return Handler


def running_server(handler_fn) -> RunningServer:
    return RunningServer(handler_fn)


def read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("content-length", "0"))
    return json.loads(handler.rfile.read(length).decode("utf-8"))


def write_json(handler: BaseHTTPRequestHandler, status: int, body: Mapping[str, Any]) -> None:
    encoded = json.dumps(body).encode("utf-8")
    handler.send_response(status)
    handler.send_header("content-type", "application/json")
    handler.send_header("content-length", str(len(encoded)))
    handler.end_headers()
    handler.wfile.write(encoded)


if __name__ == "__main__":
    unittest.main()
