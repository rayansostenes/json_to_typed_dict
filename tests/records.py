"""Record streams shared by the tests."""

from collections.abc import Callable, Mapping

UUIDS = ["1eb82428-961f-4f9a-8f3d-00dab617a111", "f42f0e2f-fe81-40a1-a31e-69a4a596148d"]
SHA256 = "380ac510146667ccf97fb52e097ff6ad6457ebcb4107a005e4769f1be346d4e5"

PAYLOADS: dict[str, Callable[[int], dict[str, object]]] = {
    "file_rendered": lambda i: {"fileSize": i, "pages": i % 7},
    "user_signed_up": lambda i: {"email": f"u{i}@x.io", "plan": "free"},
    "invoice_paid": lambda i: {"amount": i / 3, "lines": [{"sku": "A", "qty": i}]},
}


def events(count: int = 90) -> list[dict[str, object]]:
    """An event stream where the tag sits outside the payload that changes shape."""
    kinds = list(PAYLOADS)
    return [
        {"id": i, "event_type": kind, "payload": PAYLOADS[kind](i)}
        for i in range(count)
        for kind in [kinds[i % len(kinds)]]
    ]


def alternating(
    *shapes: Mapping[str, object], count: int = 60
) -> list[Mapping[str, object]]:
    return [shapes[i % len(shapes)] for i in range(count)]
