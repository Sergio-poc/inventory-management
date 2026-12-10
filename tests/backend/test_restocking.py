"""
Tests for restocking order API endpoints.
"""
from datetime import date, timedelta

import pytest

import main


@pytest.fixture(autouse=True)
def clean_restocking_orders():
    """Keep tests independent: clear the in-memory order list around each test."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


def _forecast_by_sku(client):
    return {f["item_sku"]: f for f in client.get("/api/demand").json()}


class TestRestockingOrderEndpoints:
    """Test suite for restocking order endpoints."""

    def test_demand_forecasts_include_restocking_fields(self, client):
        """Every forecast carries cost, supplier and lead time."""
        data = client.get("/api/demand").json()
        assert len(data) > 0

        for item in data:
            assert isinstance(item["unit_cost"], (int, float))
            assert item["unit_cost"] > 0
            assert isinstance(item["supplier"], str)
            assert isinstance(item["lead_time_days"], int)
            assert item["lead_time_days"] > 0

    def test_get_restocking_orders_empty(self, client):
        """No orders exist before any are submitted."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """A valid order is created with calculated totals."""
        forecasts = _forecast_by_sku(client)
        sku = "WDG-001"
        qty = 10
        expected_total = round(qty * forecasts[sku]["unit_cost"], 2)

        response = client.post(
            "/api/restocking-orders",
            json={"budget": 10000, "items": [{"sku": sku, "quantity": qty}]},
        )
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"].startswith("RST-")
        assert order["status"] == "Submitted"
        assert order["budget"] == 10000
        assert abs(order["total_cost"] - expected_total) < 0.01
        assert len(order["items"]) == 1
        assert order["items"][0]["sku"] == sku
        assert order["items"][0]["quantity"] == qty
        assert abs(order["items"][0]["line_total"] - expected_total) < 0.01

    def test_order_lead_time_is_longest_item(self, client):
        """Order lead time is the max item lead time and drives expected delivery."""
        forecasts = _forecast_by_sku(client)
        skus = ["FLT-405", "MTR-304"]
        expected_lead = max(forecasts[s]["lead_time_days"] for s in skus)

        response = client.post(
            "/api/restocking-orders",
            json={"budget": 100000, "items": [{"sku": s, "quantity": 5} for s in skus]},
        )
        assert response.status_code == 201

        order = response.json()
        assert order["lead_time_days"] == expected_lead
        assert order["order_date"] == date.today().isoformat()
        assert order["expected_delivery"] == (
            date.today() + timedelta(days=expected_lead)
        ).isoformat()

    def test_created_order_appears_in_list(self, client):
        """Submitted orders are returned by the list endpoint, newest first."""
        for qty in (1, 2):
            response = client.post(
                "/api/restocking-orders",
                json={"budget": 10000, "items": [{"sku": "WDG-001", "quantity": qty}]},
            )
            assert response.status_code == 201

        orders = client.get("/api/restocking-orders").json()
        assert len(orders) == 2
        assert orders[0]["items"][0]["quantity"] == 2
        assert orders[1]["items"][0]["quantity"] == 1
        assert orders[0]["order_number"] != orders[1]["order_number"]

    def test_order_exceeding_budget_rejected(self, client):
        """An order costing more than the budget returns 400 and is not stored."""
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 10, "items": [{"sku": "WDG-001", "quantity": 100}]},
        )
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_empty_order_rejected(self, client):
        """An order with no items returns 400."""
        response = client.post(
            "/api/restocking-orders", json={"budget": 1000, "items": []}
        )
        assert response.status_code == 400
        assert "detail" in response.json()

    def test_unknown_sku_rejected(self, client):
        """An order referencing an unknown SKU returns 400."""
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1000, "items": [{"sku": "NOPE-999", "quantity": 1}]},
        )
        assert response.status_code == 400
        assert "NOPE-999" in response.json()["detail"]

    def test_non_positive_quantity_rejected(self, client):
        """Zero or negative quantities fail validation."""
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1000, "items": [{"sku": "WDG-001", "quantity": 0}]},
        )
        assert response.status_code == 422
