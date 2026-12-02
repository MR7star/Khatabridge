def create_business(client):
    response = client.post(
        "/businesses",
        json={
            "business_name": "Corner Shop",
            "owner_name": "Sam Lee",
            "business_type": "Retail",
            "monthly_revenue": 12000,
        },
    )
    assert response.status_code == 200
    return response.json()["business"]["id"]


def add_transaction(client, business_id, amount, transaction_type, category=None):
    response = client.post(
        f"/businesses/{business_id}/transactions",
        json={
            "transaction_date": "2026-12-01",
            "description": "Category summary test transaction",
            "amount": amount,
            "transaction_type": transaction_type,
            "category": category,
        },
    )
    assert response.status_code == 200


def test_category_summary_groups_income_expenses_and_uncategorized(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 100, "income", "Sales")
    add_transaction(client, business_id, 25, "expense", "Supplies")
    add_transaction(client, business_id, 5, "expense", "Supplies")
    add_transaction(client, business_id, 0.1, "income")
    add_transaction(client, business_id, 0.2, "income")
    add_transaction(client, business_id, 0.05, "expense")

    response = client.get(f"/businesses/{business_id}/category-summary")

    assert response.status_code == 200
    assert response.json() == {
        "category_summaries": [
            {
                "category": "Sales",
                "total_income": "100.0",
                "total_expenses": "0",
                "net_cash_flow": "100.0",
                "transaction_count": 1,
            },
            {
                "category": "Supplies",
                "total_income": "0",
                "total_expenses": "30.0",
                "net_cash_flow": "-30.0",
                "transaction_count": 2,
            },
            {
                "category": "Uncategorized",
                "total_income": "0.3",
                "total_expenses": "0.05",
                "net_cash_flow": "0.25",
                "transaction_count": 3,
            },
        ]
    }


def test_category_summary_returns_404_for_nonexistent_business(client):
    response = client.get("/businesses/999/category-summary")

    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}
