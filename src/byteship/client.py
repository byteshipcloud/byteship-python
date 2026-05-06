from __future__ import annotations

import http.client
import json
import mimetypes
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, Mapping, Optional
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen

DEFAULT_BASE_URL = "https://api.byteship.dev"
UPLOAD_CHUNK_SIZE = 64 * 1024
USER_AGENT = "byteship-python/0.1.0"


class Visibility(str, Enum):
    PRIVATE = "private"
    PUBLIC = "public"


class FileStatus(str, Enum):
    PENDING = "pending"
    UPLOADING = "uploading"
    READY = "ready"
    FAILED = "failed"
    DELETED = "deleted"


class UploadMethod(str, Enum):
    SINGLE = "single"
    MULTIPART = "multipart"


class UploadSessionStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    ABORTED = "aborted"
    EXPIRED = "expired"


@dataclass(frozen=True)
class UploadToken:
    expires_at: datetime
    token: str


@dataclass(frozen=True)
class CreateUploadTokenResponse:
    upload_token: UploadToken


@dataclass(frozen=True)
class PendingFile:
    id: str
    path: str
    status: FileStatus
    url: Optional[str]


@dataclass(frozen=True)
class UploadSession:
    expires_at: datetime
    file_id: str
    headers: Mapping[str, str]
    id: str
    key: str
    method: UploadMethod
    url: str


@dataclass(frozen=True)
class CreateUploadResponse:
    file: PendingFile
    upload: UploadSession


@dataclass(frozen=True)
class UploadedFile:
    byte_size: int
    etag: Optional[str]
    filename: str
    id: str
    path: str
    status: FileStatus
    url: Optional[str]
    visibility: Visibility


@dataclass(frozen=True)
class CompletedUploadSession:
    id: str
    status: UploadSessionStatus


@dataclass(frozen=True)
class CompleteUploadResponse:
    file: UploadedFile
    upload: CompletedUploadSession


@dataclass(frozen=True)
class SignedURL:
    expires_at: datetime
    file_id: str
    path: Optional[str]
    url: str


@dataclass(frozen=True)
class CreateSignedURLResponse:
    signed_url: SignedURL


@dataclass(frozen=True)
class File:
    byte_size: int
    content_type: str
    created_at: datetime
    filename: str
    id: str
    metadata: Mapping[str, Any]
    path: str
    status: FileStatus
    url: Optional[str]
    visibility: Visibility


@dataclass(frozen=True)
class GetFileResponse:
    file: File


@dataclass(frozen=True)
class DeletedFile:
    id: str
    path: Optional[str]
    status: FileStatus


@dataclass(frozen=True)
class DeleteFileResponse:
    file: DeletedFile


@dataclass(frozen=True)
class UploadProgress:
    loaded: int
    percent: float
    total: int


@dataclass(frozen=True)
class UploadInput:
    file: BinaryIO
    filename: Optional[str] = None
    content_type: Optional[str] = None
    byte_size: Optional[int] = None
    checksum_sha256: Optional[str] = None
    folder: Optional[str] = None
    metadata: Optional[Mapping[str, Any]] = None
    path: Optional[str] = None
    visibility: Optional[Visibility] = None


@dataclass(frozen=True)
class UploadManyProgress:
    file: UploadInput
    index: int
    loaded: int
    percent: float
    total: int


@dataclass(frozen=True)
class UploadManyResult:
    input: UploadInput
    status: str
    error: Optional[Exception] = None
    file: Optional[UploadedFile] = None


class ByteshipError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Optional[Mapping[str, Any]] = None,
        status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details
        self.status = status

    def __str__(self) -> str:
        if self.code:
            return f"{self.code}: {super().__str__()}"
        return super().__str__()


class ByteshipClient:
    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        upload_token: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60,
    ) -> None:
        auth_token = api_key or upload_token
        if not auth_token:
            raise ByteshipError(
                "missing_auth_token",
                "Byteship API key or upload token is required.",
            )

        self._auth_token = auth_token
        self._base_url = base_url.rstrip("/") + "/"
        self._timeout = timeout

    def create_upload_token(
        self,
        *,
        expires_in_seconds: Optional[int] = None,
        folder: Optional[str] = None,
        max_upload_bytes: Optional[int] = None,
        visibility: Optional[Visibility] = None,
    ) -> CreateUploadTokenResponse:
        payload = _omit_none(
            {
                "expiresInSeconds": expires_in_seconds,
                "folder": folder,
                "maxUploadBytes": max_upload_bytes,
                "visibility": visibility,
            }
        )
        data = self._request_json("POST", "/v1/upload-tokens", payload)
        token = data["uploadToken"]
        return CreateUploadTokenResponse(
            upload_token=UploadToken(
                expires_at=_parse_datetime(token["expiresAt"]),
                token=token["token"],
            )
        )

    def create_upload(
        self,
        *,
        byte_size: int,
        content_type: str,
        filename: str,
        checksum_sha256: Optional[str] = None,
        folder: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        visibility: Optional[Visibility] = None,
    ) -> CreateUploadResponse:
        payload = _omit_none(
            {
                "byteSize": byte_size,
                "checksumSha256": checksum_sha256,
                "contentType": content_type,
                "filename": filename,
                "folder": folder,
                "metadata": metadata,
                "visibility": visibility,
            }
        )
        data = self._request_json("POST", "/v1/uploads", payload)
        return _create_upload_response(data)

    def create_file_upload(
        self,
        path: str,
        *,
        byte_size: int,
        content_type: str,
        checksum_sha256: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        visibility: Optional[Visibility] = None,
    ) -> CreateUploadResponse:
        payload = _omit_none(
            {
                "byteSize": byte_size,
                "checksumSha256": checksum_sha256,
                "contentType": content_type,
                "metadata": metadata,
                "visibility": visibility,
            }
        )
        data = self._request_json("PUT", f"/v1/files/{_quote_file_path(path)}", payload)
        return _create_upload_response(data)

    def complete_upload(
        self,
        upload_id: str,
        *,
        file_id: str,
        key: str,
    ) -> CompleteUploadResponse:
        data = self._request_json(
            "POST",
            f"/v1/uploads/{quote(upload_id)}/complete",
            {"fileId": file_id, "key": key},
        )
        return _complete_upload_response(data)

    def create_signed_url(
        self,
        file_path_or_id: str,
        *,
        expires_in_seconds: Optional[int] = None,
    ) -> CreateSignedURLResponse:
        payload = _omit_none({"expiresInSeconds": expires_in_seconds})
        data = self._request_json(
            "POST",
            f"/v1/files/{_quote_file_path(file_path_or_id)}/signed-url",
            payload,
        )
        signed_url = data["signedUrl"]
        return CreateSignedURLResponse(
            signed_url=SignedURL(
                expires_at=_parse_datetime(signed_url["expiresAt"]),
                file_id=signed_url["fileId"],
                path=signed_url.get("path"),
                url=signed_url["url"],
            )
        )

    def get_file(self, file_path_or_id: str) -> GetFileResponse:
        data = self._request_json("GET", f"/v1/files/{_quote_file_path(file_path_or_id)}")
        file = data["file"]
        return GetFileResponse(
            file=File(
                byte_size=file["byteSize"],
                content_type=file["contentType"],
                created_at=_parse_datetime(file["createdAt"]),
                filename=file["filename"],
                id=file["id"],
                metadata=file.get("metadata", {}),
                path=file["path"],
                status=FileStatus(file["status"]),
                url=file.get("url"),
                visibility=Visibility(file["visibility"]),
            )
        )

    def delete_file(self, file_path_or_id: str) -> DeleteFileResponse:
        data = self._request_json("DELETE", f"/v1/files/{_quote_file_path(file_path_or_id)}")
        file = data["file"]
        return DeleteFileResponse(
            file=DeletedFile(
                id=file["id"],
                path=file.get("path"),
                status=FileStatus(file["status"]),
            )
        )

    def upload(
        self,
        file: BinaryIO,
        *,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
        byte_size: Optional[int] = None,
        checksum_sha256: Optional[str] = None,
        folder: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        path: Optional[str] = None,
        visibility: Optional[Visibility] = None,
        on_progress: Optional[Callable[[UploadProgress], None]] = None,
    ) -> UploadedFile:
        resolved_filename = _resolve_filename(file, filename)
        resolved_content_type = _resolve_content_type(resolved_filename, content_type)
        resolved_byte_size = _resolve_byte_size(file, byte_size)

        if path is None:
            created = self.create_upload(
                byte_size=resolved_byte_size,
                checksum_sha256=checksum_sha256,
                content_type=resolved_content_type,
                filename=resolved_filename,
                folder=folder,
                metadata=metadata,
                visibility=visibility,
            )
        else:
            created = self.create_file_upload(
                path,
                byte_size=resolved_byte_size,
                checksum_sha256=checksum_sha256,
                content_type=resolved_content_type,
                metadata=metadata,
                visibility=visibility,
            )

        self._upload_to_url(
            created.upload.url,
            file,
            byte_size=resolved_byte_size,
            headers=created.upload.headers,
            on_progress=on_progress,
        )

        completed = self.complete_upload(
            created.upload.id,
            file_id=created.file.id,
            key=created.upload.key,
        )
        return completed.file

    def upload_many(
        self,
        files: Iterable[UploadInput],
        *,
        concurrency: int = 3,
        folder: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        path_prefix: Optional[str] = None,
        visibility: Optional[Visibility] = None,
        on_file_progress: Optional[Callable[[UploadManyProgress], None]] = None,
    ) -> list[UploadManyResult]:
        file_list = list(files)
        if not file_list:
            return []

        max_workers = max(1, min(int(concurrency), len(file_list)))
        results: list[Optional[UploadManyResult]] = [None] * len(file_list)

        def run_one(index: int, item: UploadInput) -> None:
            def progress(progress_value: UploadProgress) -> None:
                if on_file_progress:
                    on_file_progress(
                        UploadManyProgress(
                            file=item,
                            index=index,
                            loaded=progress_value.loaded,
                            percent=progress_value.percent,
                            total=progress_value.total,
                        )
                    )

            try:
                uploaded = self.upload(
                    item.file,
                    byte_size=item.byte_size,
                    checksum_sha256=item.checksum_sha256,
                    content_type=item.content_type,
                    filename=item.filename,
                    folder=item.folder if item.folder is not None else folder,
                    metadata=item.metadata if item.metadata is not None else metadata,
                    on_progress=progress,
                    path=item.path or _join_file_path(path_prefix, item.filename),
                    visibility=(
                        item.visibility if item.visibility is not None else visibility
                    ),
                )
                results[index] = UploadManyResult(
                    input=item,
                    file=uploaded,
                    status="fulfilled",
                )
            except Exception as error:  # noqa: BLE001 - batch results preserve failures.
                results[index] = UploadManyResult(
                    input=item,
                    error=error,
                    status="rejected",
                )

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(run_one, index, item)
                for index, item in enumerate(file_list)
            ]
            for future in futures:
                future.result()

        return [result for result in results if result is not None]

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Optional[Mapping[str, Any]] = None,
    ) -> Mapping[str, Any]:
        body: Optional[bytes] = None
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._auth_token}",
            "User-Agent": USER_AGENT,
        }
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(
            urljoin(self._base_url, path.lstrip("/")),
            data=body,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(request, timeout=self._timeout) as response:
                return _read_json(response.read())
        except HTTPError as error:
            raise _error_from_http_error(error) from error

    def _upload_to_url(
        self,
        upload_url: str,
        file: BinaryIO,
        *,
        byte_size: int,
        headers: Mapping[str, str],
        on_progress: Optional[Callable[[UploadProgress], None]],
    ) -> None:
        parsed = urlparse(upload_url)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        if parsed.scheme == "https":
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                parsed.netloc,
                timeout=self._timeout,
            )
        elif parsed.scheme == "http":
            connection = http.client.HTTPConnection(parsed.netloc, timeout=self._timeout)
        else:
            raise ByteshipError(
                "invalid_upload_url",
                f"Unsupported upload URL scheme: {parsed.scheme}",
            )

        try:
            connection.putrequest("PUT", path)
            connection.putheader("Content-Length", str(byte_size))
            connection.putheader("User-Agent", USER_AGENT)
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders()

            loaded = 0
            while True:
                chunk = file.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                loaded += len(chunk)
                connection.send(chunk)
                if on_progress:
                    on_progress(
                        UploadProgress(
                            loaded=loaded,
                            percent=_progress_percent(loaded, byte_size),
                            total=byte_size,
                        )
                    )

            response = connection.getresponse()
            response_body = response.read()
            if response.status < 200 or response.status >= 300:
                raise ByteshipError(
                    "upload_failed",
                    f"Upload failed with status {response.status}",
                    details=_read_json_or_none(response_body),
                    status=response.status,
                )

            if on_progress:
                on_progress(UploadProgress(loaded=byte_size, percent=100, total=byte_size))
        finally:
            connection.close()


def _create_upload_response(data: Mapping[str, Any]) -> CreateUploadResponse:
    file = data["file"]
    upload = data["upload"]
    return CreateUploadResponse(
        file=PendingFile(
            id=file["id"],
            path=file["path"],
            status=FileStatus(file["status"]),
            url=file.get("url"),
        ),
        upload=UploadSession(
            expires_at=_parse_datetime(upload["expiresAt"]),
            file_id=upload["fileId"],
            headers=upload.get("headers", {}),
            id=upload["id"],
            key=upload["key"],
            method=UploadMethod(upload["method"]),
            url=upload["url"],
        ),
    )


def _complete_upload_response(data: Mapping[str, Any]) -> CompleteUploadResponse:
    file = data["file"]
    upload = data["upload"]
    return CompleteUploadResponse(
        file=UploadedFile(
            byte_size=file["byteSize"],
            etag=file.get("etag"),
            filename=file["filename"],
            id=file["id"],
            path=file["path"],
            status=FileStatus(file["status"]),
            url=file.get("url"),
            visibility=Visibility(file["visibility"]),
        ),
        upload=CompletedUploadSession(
            id=upload["id"],
            status=UploadSessionStatus(upload["status"]),
        ),
    )


def _resolve_filename(file: BinaryIO, filename: Optional[str]) -> str:
    if filename:
        return filename

    name = getattr(file, "name", None)
    if isinstance(name, str) and name:
        return Path(name).name

    return "upload"


def _resolve_content_type(filename: str, content_type: Optional[str]) -> str:
    if content_type:
        return content_type

    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _resolve_byte_size(file: BinaryIO, byte_size: Optional[int]) -> int:
    if byte_size is not None:
        if byte_size < 0:
            raise ByteshipError("invalid_byte_size", "Upload byte size cannot be negative.")
        return byte_size

    fileno = getattr(file, "fileno", None)
    if callable(fileno):
        try:
            current = file.tell()
            stat = os.fstat(fileno())
            size = stat.st_size - current
            if size >= 0:
                return size
        except (OSError, AttributeError):
            pass

    seek = getattr(file, "seek", None)
    tell = getattr(file, "tell", None)
    if callable(seek) and callable(tell):
        try:
            current = tell()
            end = seek(0, os.SEEK_END)
            seek(current, os.SEEK_SET)
            size = end - current
            if size >= 0:
                return size
        except (OSError, AttributeError):
            pass

    raise ByteshipError(
        "missing_byte_size",
        "Upload byte size is required for non-seekable file objects.",
    )


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _progress_percent(loaded: int, total: int) -> float:
    if total <= 0:
        return 0
    return min(100, (loaded / total) * 100)


def _omit_none(values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _quote_file_path(path: str) -> str:
    return "/".join(
        quote(segment)
        for segment in path.strip("/").split("/")
        if segment
    )


def _join_file_path(prefix: Optional[str], filename: Optional[str]) -> Optional[str]:
    if not prefix:
        return None
    name = filename or "upload"
    return "/".join(
        segment
        for value in (prefix, name)
        for segment in value.strip("/").split("/")
        if segment
    )


def _read_json(body: bytes) -> Mapping[str, Any]:
    return json.loads(body.decode("utf-8"))


def _read_json_or_none(body: bytes) -> Optional[Mapping[str, Any]]:
    if not body:
        return None
    try:
        return _read_json(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _error_from_http_error(error: HTTPError) -> ByteshipError:
    details = _read_json_or_none(error.read())
    code = "api_request_failed"
    message = f"Byteship API request failed with status {error.code}"

    if details:
        error_code = details.get("error")
        detail_message = details.get("detail")
        if isinstance(error_code, str) and error_code:
            code = error_code
        if isinstance(detail_message, str) and detail_message:
            message = detail_message

    return ByteshipError(code, message, details=details, status=error.code)
