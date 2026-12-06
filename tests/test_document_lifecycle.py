from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.app.models import Document
from backend.app.routers.documents import get_upload_directory


FINANCIAL_FIXTURE = b"%PDF-1.7\nSynthetic receipt for a test shop\n%%EOF\n"


def register_and_login(client, label):
    credentials = {
        "login_identifier": f"{label}-{uuid4().hex}@example.test",
        "password": "synthetic test passphrase",
    }
    assert client.post("/auth/register", json=credentials).status_code == 201
    login = client.post("/auth/login", json=credentials)
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def create_owned_business(client, headers):
    response = client.post("/businesses", headers=headers, json={
        "business_name": "Synthetic Shop",
        "owner_name": "Synthetic Contact",
        "business_type": "Retail",
        "monthly_revenue": 500,
    })
    assert response.status_code == 201
    return response.json()["business"]["id"]


def upload_receipt(client, headers, business_id):
    response = client.post(
        f"/businesses/{business_id}/documents", headers=headers,
        files={"file": ("receipt.pdf", FINANCIAL_FIXTURE, "application/pdf")},
    )
    assert response.status_code == 201
    return response.json()["document"]


def exercise_document_lifecycle(client, sessions, uploads):
    first = register_and_login(client, "owner")
    second = register_and_login(client, "other")
    first_business = create_owned_business(client, first)
    second_business = create_owned_business(client, second)
    first_doc = upload_receipt(client, first, first_business)
    second_doc = upload_receipt(client, second, second_business)

    for headers, business, created, other_headers, other_doc in (
        (first, first_business, first_doc, second, second_doc),
        (second, second_business, second_doc, first, first_doc),
    ):
        collection = f"/businesses/{business}/documents"
        path = f"{collection}/{created['id']}"
        items = client.get(collection, headers=headers).json()["items"]
        assert items == [created]
        assert client.get(path, headers=headers).json() == {"document": created}
        download = client.get(f"{path}/download", headers=headers)
        assert download.status_code == 200 and download.content == FINANCIAL_FIXTURE
        assert client.get(collection, headers=other_headers).status_code == 404
        assert client.get(path, headers=other_headers).status_code == 404
        assert client.get(f"{path}/download", headers=other_headers).status_code == 404
        assert client.delete(path, headers=other_headers).status_code == 404
        assert client.get(f"{collection}/{other_doc['id']}", headers=headers).status_code == 404

    for headers, business, doc in ((first, first_business, first_doc), (second, second_business, second_doc)):
        path = f"/businesses/{business}/documents/{doc['id']}"
        with sessions() as db:
            file_path = uploads / db.get(Document, doc["id"]).file_path
        assert file_path.read_bytes() == FINANCIAL_FIXTURE
        assert client.delete(path, headers=headers).status_code == 204
        assert not file_path.exists()
        assert client.get(path, headers=headers).status_code == 404
        assert client.get(f"{path}/download", headers=headers).status_code == 404
    with sessions() as db:
        assert db.scalars(select(Document.id).where(Document.id.in_([first_doc["id"], second_doc["id"]]))).all() == []
    assert not any(path.is_file() for path in uploads.rglob("*"))


def test_registered_users_complete_isolated_document_lifecycles(
    test_db_session_factory, tmp_path,
):
    uploads = tmp_path / "uploads"
    app.dependency_overrides[get_upload_directory] = lambda: uploads
    exercise_document_lifecycle(TestClient(app), test_db_session_factory, uploads)
