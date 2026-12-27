"""Tests for PiShock, OpenShock, and backend registry."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest

from rlaif.backends import (
    BackendAuthError,
    BackendError,
    BackendOfflineError,
    BackendRejectedError,
    OpenShockBackend,
    PiShockBackend,
    build_backend,
)


def _mock_client(handler: Any, base_url: str) -> httpx2.Client:
    return httpx2.Client(base_url=base_url, transport=httpx2.MockTransport(handler))


class TestPiShockBackend:
    def test_info_and_fire_happy_path_caches_account(self) -> None:
        calls: list[tuple[str, str, dict[str, Any] | None]] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content) if request.content else None
            calls.append((request.method, request.url.path, body))
            if request.url.path == "/Account":
                return httpx2.Response(200, json={"UserId": 42, "Username": "alice"})
            if request.url.path == "/Share/GetShared":
                assert request.headers["X-PiShock-UserId"] == "42"
                return httpx2.Response(
                    200,
                    json=[
                        {
                            "ShareCode": "ABCD1234",
                            "Name": "Collar 1",
                            "IsV3": True,
                            "CanShock": True,
                            "Locked": False,
                            "Paused": False,
                        }
                    ],
                )
            if request.url.path == "/Shockers/OperateByShare/ABCD1234":
                assert request.headers["X-PiShock-UserId"] == "42"
                return httpx2.Response(204)
            return httpx2.Response(404)

        backend = PiShockBackend(
            username="alice",
            api_token="tok",
            shocker_id="ABCD1234",
            client=_mock_client(handler, "https://api.pishock.com"),
        )
        info = backend.info()
        assert info.online is True
        assert info.name == "Collar 1"
        assert info.error is None

        backend.fire(intensity=30, duration_s=1.5)
        assert [c[1] for c in calls] == [
            "/Account",
            "/Share/GetShared",
            "/Shockers/OperateByShare/ABCD1234",
        ]
        fire_body = calls[2][2]
        assert fire_body == {
            "AgentName": "rlaif",
            "Operation": 0,
            "Intensity": 30,
            "Duration": 1500,
            "IntensityAsPercentage": False,
        }

    def test_info_reports_share_configuration_problems(self) -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/Account":
                return httpx2.Response(200, json={"UserId": 7, "Username": "bob"})
            return httpx2.Response(
                200,
                json=[
                    {
                        "ShareCode": "CODE",
                        "Name": "Hub",
                        "IsV3": False,
                        "CanShock": False,
                        "Locked": True,
                        "Paused": True,
                    }
                ],
            )

        backend = PiShockBackend(
            username="alice",
            api_token="tok",
            shocker_id="CODE",
            client=_mock_client(handler, "https://api.pishock.com"),
        )
        info = backend.info()
        assert info.online is True
        assert info.error is not None
        assert "bob" in info.error
        assert "V3" in info.error
        assert "locked" in info.error
        assert "paused" in info.error

    @pytest.mark.parametrize(
        ("status", "exc_type"),
        [
            (401, BackendAuthError),
            (403, BackendAuthError),
            (404, BackendOfflineError),
            (405, BackendRejectedError),
            (406, BackendRejectedError),
            (410, BackendRejectedError),
            (412, BackendRejectedError),
            (416, BackendRejectedError),
            (503, BackendRejectedError),
            (500, BackendError),
        ],
    )
    def test_fire_status_mapping(self, status: int, exc_type: type[BackendError]) -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/Account":
                return httpx2.Response(200, json={"UserId": 1, "Username": "alice"})
            return httpx2.Response(status, text="nope")

        backend = PiShockBackend(
            username="alice",
            api_token="tok",
            shocker_id="CODE",
            client=_mock_client(handler, "https://api.pishock.com"),
        )
        with pytest.raises(exc_type):
            backend.fire(intensity=10, duration_s=1.0)

    def test_fire_network_timeout_maps_to_offline(self) -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/Account":
                return httpx2.Response(200, json={"UserId": 1, "Username": "alice"})
            raise httpx2.ReadTimeout("timed out")

        backend = PiShockBackend(
            username="alice",
            api_token="tok",
            shocker_id="CODE",
            client=_mock_client(handler, "https://api.pishock.com"),
        )
        with pytest.raises(BackendOfflineError):
            backend.fire(intensity=10, duration_s=1.0)


class TestOpenShockBackend:
    def test_info_and_fire_happy_path(self) -> None:
        seen_body: dict[str, Any] = {}

        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/1/shockers/uuid-1":
                return httpx2.Response(200, json={"data": {"name": "Desk Hub", "isPaused": False}})
            if request.url.path == "/2/shockers/control":
                seen_body.update(json.loads(request.content))
                return httpx2.Response(200, json={"message": "ok"})
            return httpx2.Response(404)

        backend = OpenShockBackend(
            api_token="tok",
            shocker_id="uuid-1",
            client=_mock_client(handler, "https://api.openshock.app"),
        )
        info = backend.info()
        assert info.online is True
        assert info.name == "Desk Hub"
        assert info.error is None

        backend.fire(intensity=25, duration_s=0.1)  # clamped to min 300ms
        assert seen_body == {
            "shocks": [
                {
                    "id": "uuid-1",
                    "type": "Shock",
                    "intensity": 25,
                    "duration": 300,
                    "exclusive": True,
                }
            ],
            "customName": "rlaif",
        }

    def test_info_paused_and_offline(self) -> None:
        backend_paused = OpenShockBackend(
            api_token="tok",
            shocker_id="uuid-1",
            client=_mock_client(
                lambda _r: httpx2.Response(200, json={"name": "Flat", "isPaused": True}),
                "https://api.openshock.app",
            ),
        )
        info = backend_paused.info()
        assert info.online is True
        assert info.name == "Flat"
        assert info.error == "device is paused"

        backend_404 = OpenShockBackend(
            api_token="tok",
            shocker_id="missing",
            client=_mock_client(lambda _r: httpx2.Response(404), "https://api.openshock.app"),
        )
        assert backend_404.info().online is False

    @pytest.mark.parametrize(
        ("status", "exc_type"),
        [
            (401, BackendAuthError),
            (403, BackendAuthError),
            (404, BackendOfflineError),
            (412, BackendRejectedError),
            (422, BackendRejectedError),
            (500, BackendError),
        ],
    )
    def test_fire_status_mapping(self, status: int, exc_type: type[BackendError]) -> None:
        backend = OpenShockBackend(
            api_token="tok",
            shocker_id="uuid-1",
            client=_mock_client(lambda _r: httpx2.Response(status, text="err"), "https://api.openshock.app"),
        )
        with pytest.raises(exc_type):
            backend.fire(intensity=15, duration_s=1.0)


def test_build_backend_rejects_cross_channel_kind() -> None:
    with pytest.raises(ValueError, match="unknown negative backend"):
        build_backend("negative", "intiface", {}, label="negative")
    with pytest.raises(ValueError, match="unknown positive backend"):
        build_backend("positive", "pishock", {}, label="positive")
