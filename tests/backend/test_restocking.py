"""
Tests for the restocking order endpoints.

Orders are written to disk, so every test points the save path at a temp file
and restores the in-memory list afterwards. The real data file is never touched.
"""
import json
from datetime import date, timedelta

import pytest

import mock_data


@pytest.fixture(autouse=True)
def isolated_restocking_store(tmp_path, monkeypatch):
    """Redirect saves to a temp file and reset the shared in-memory list."""
    saved = list(mock_data.restocking_orders)
    monkeypatch.setattr(mock_data, "RESTOCKING_ORDERS_PATH", str(tmp_path / "restocking_orders.json"))
    mock_data.restocking_orders.clear()
    yield
    mock_data.restocking_orders.clear()
    mock_data.restocking_orders.extend(saved)


class TestCreateRestockingOrder:
    def test_creates_order_with_server_side_cost_and_lead_time(self, client):
        # WDG-001: unit_cost 42.50, lead 14 days. GSK-203: unit_cost 8.75, lead 7 days.
        response = client.post("/api/restocking-orders", json={
            "items": [
                {"item_sku": "WDG-001", "quantity": 10},
                {"item_sku": "GSK-203", "quantity": 4},
            ]
        })

        assert response.status_code == 201
        data = response.json()
        assert data["status"] == "Submitted"
        assert data["total_cost"] == pytest.approx(42.50 * 10 + 8.75 * 4)
        # Order lead time is the longest line lead time (WDG-001 = 14 days)
        assert data["lead_time_days"] == 14
        expected = (date.today() + timedelta(days=14)).isoformat()
        assert data["expected_delivery_date"] == expected

    def test_ignores_client_supplied_prices(self, client):
        # Extra fields such as unit_cost must not change the stored price
        response = client.post("/api/restocking-orders", json={
            "items": [{"item_sku": "WDG-001", "quantity": 1, "unit_cost": 0.01}]
        })

        assert response.status_code == 201
        assert response.json()["items"][0]["unit_cost"] == 42.50

    def test_unknown_sku_returns_404(self, client):
        response = client.post("/api/restocking-orders", json={
            "items": [{"item_sku": "NOPE-999", "quantity": 1}]
        })

        assert response.status_code == 404
        assert "NOPE-999" in response.json()["detail"]

    def test_empty_items_returns_422(self, client):
        response = client.post("/api/restocking-orders", json={"items": []})

        assert response.status_code == 422

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_returns_422(self, client, quantity):
        response = client.post("/api/restocking-orders", json={
            "items": [{"item_sku": "WDG-001", "quantity": quantity}]
        })

        assert response.status_code == 422

    def test_order_is_persisted_to_file(self, client, tmp_path):
        client.post("/api/restocking-orders", json={
            "items": [{"item_sku": "FLT-405", "quantity": 2}]
        })

        saved = json.loads((tmp_path / "restocking_orders.json").read_text())
        assert len(saved) == 1
        assert saved[0]["items"][0]["item_sku"] == "FLT-405"


class TestListRestockingOrders:
    def test_returns_newest_first(self, client):
        client.post("/api/restocking-orders", json={"items": [{"item_sku": "WDG-001", "quantity": 1}]})
        client.post("/api/restocking-orders", json={"items": [{"item_sku": "FLT-405", "quantity": 1}]})

        response = client.get("/api/restocking-orders")

        assert response.status_code == 200
        ids = [o["id"] for o in response.json()]
        assert ids == sorted(ids, reverse=True)
        assert len(ids) == 2

    def test_empty_when_no_orders(self, client):
        response = client.get("/api/restocking-orders")

        assert response.status_code == 200
        assert response.json() == []


class TestDemandForecastFields:
    def test_forecasts_include_unit_cost_and_lead_time(self, client):
        response = client.get("/api/demand")

        assert response.status_code == 200
        for item in response.json():
            assert item["unit_cost"] > 0
            assert item["lead_time_days"] > 0
