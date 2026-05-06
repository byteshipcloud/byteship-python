# Byteship Python SDK

Python client for the Byteship upload API.

```python
import os
from byteship import ByteshipClient, Visibility

client = ByteshipClient(api_key=os.environ["BYTESHIP_API_KEY"])

with open("photo.jpg", "rb") as photo:
    uploaded = client.upload(
        photo,
        filename="photo.jpg",
        content_type="image/jpeg",
        path="uploads/photo.jpg",
        visibility=Visibility.PUBLIC,
    )

print(uploaded.id, uploaded.url)
```

## Browser Upload Tokens

```python
token = client.create_upload_token(
    folder="avatars",
    visibility=Visibility.PUBLIC,
    max_upload_bytes=10 * 1024 * 1024,
)

print(token.upload_token.token)
```

## Private Files

```python
with open("contract.pdf", "rb") as document:
    private_file = client.upload(
        document,
        filename="contract.pdf",
        content_type="application/pdf",
        path="contracts/contract.pdf",
        visibility=Visibility.PRIVATE,
    )

signed_url = client.create_signed_url(
    private_file.path,
    expires_in_seconds=15 * 60,
)

print(signed_url.signed_url.url)
```

## Features

- `upload` creates an upload session, streams bytes to storage, and completes it.
- `upload_many` uploads batches with bounded concurrency.
- `create_upload_token` mints scoped browser upload tokens from trusted server code.
- `create_file_upload`, `create_upload`, and `complete_upload` expose the lower-level upload lifecycle.
- `get_file`, `create_signed_url`, and `delete_file` cover file management and private delivery.
- `ByteshipError` exposes structured API errors with `code`, `status`, and `details`.
- No runtime dependencies; the SDK uses the Python standard library.
