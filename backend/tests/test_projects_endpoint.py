from __future__ import annotations


def test_list_projects_empty_by_default(client):
    response = client.get("/projects")

    assert response.status_code == 200
    assert response.json() == []


def test_create_and_get_project(client):
    create_response = client.post(
        "/projects", json={"name": "Website Redesign", "tags": ["pro", "client-x"]}
    )
    assert create_response.status_code == 200
    body = create_response.json()
    assert body["name"] == "Website Redesign"
    assert body["status"] == "active"
    assert body["tags"] == ["pro", "client-x"]

    get_response = client.get(f"/projects/{body['id']}")
    assert get_response.status_code == 200
    assert get_response.json()["id"] == body["id"]


def test_list_projects_after_create(client):
    client.post("/projects", json={"name": "A"})
    client.post("/projects", json={"name": "B"})

    response = client.get("/projects")

    assert {p["name"] for p in response.json()} == {"A", "B"}


def test_list_projects_filters_by_status_and_tag(client):
    active = client.post("/projects", json={"name": "Active", "tags": ["perso"]}).json()
    archived = client.post("/projects", json={"name": "Archived", "tags": ["pro"]}).json()
    client.patch(f"/projects/{archived['id']}", json={"status": "archived"})

    by_status = client.get("/projects", params={"status": "active"}).json()
    assert [p["id"] for p in by_status] == [active["id"]]

    by_tag = client.get("/projects", params={"tag": "perso"}).json()
    assert [p["id"] for p in by_tag] == [active["id"]]


def test_list_projects_invalid_status_returns_400(client):
    response = client.get("/projects", params={"status": "not-a-status"})

    assert response.status_code == 400


def test_get_missing_project_returns_404(client):
    response = client.get("/projects/does-not-exist")

    assert response.status_code == 404


def test_update_project(client):
    created = client.post("/projects", json={"name": "Old"}).json()

    response = client.patch(f"/projects/{created['id']}", json={"name": "New", "status": "archived"})

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "New"
    assert body["status"] == "archived"


def test_update_missing_project_returns_404(client):
    response = client.patch("/projects/does-not-exist", json={"name": "X"})

    assert response.status_code == 404


def test_update_project_invalid_status_returns_400(client):
    created = client.post("/projects", json={"name": "X"}).json()

    response = client.patch(f"/projects/{created['id']}", json={"status": "not-a-status"})

    assert response.status_code == 400


def test_delete_project(client):
    created = client.post("/projects", json={"name": "X"}).json()

    delete_response = client.delete(f"/projects/{created['id']}")
    assert delete_response.status_code == 200
    assert delete_response.json() == {"deleted": True, "id": created["id"]}

    assert client.get(f"/projects/{created['id']}").status_code == 404


def test_delete_missing_project_returns_404(client):
    response = client.delete("/projects/does-not-exist")

    assert response.status_code == 404


def test_create_project_with_root_path_and_repository_together(client):
    """Both fields fillable simultaneously — never one-or-the-other
    (Workspace/Filesystem tool layer, fixes the old folder-XOR-repo UI)."""
    response = client.post(
        "/projects",
        json={
            "name": "Both", "root_path": "/tmp/both", "repository": "owner/repo",
            "branch": "main",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["root_path"] == "/tmp/both"
    assert body["repository"] == "owner/repo"
    assert body["branch"] == "main"
    assert body["validation_status"] == "unvalidated"


def test_validate_project_persists_real_result(client, tmp_path):
    created = client.post(
        "/projects", json={"name": "Real", "root_path": str(tmp_path)}
    ).json()
    assert created["validation_status"] == "unvalidated"

    response = client.post(f"/projects/{created['id']}/validate")

    assert response.status_code == 200
    body = response.json()
    assert body["validation_status"] == "valid"
    assert body["validated_accessible"] is True
    assert body["validated_readable"] is True
    assert body["validated_writable"] is True
    assert body["validated_at"] is not None


def test_validate_project_missing_path_marks_invalid(client, tmp_path):
    created = client.post(
        "/projects", json={"name": "Missing", "root_path": str(tmp_path / "nope")}
    ).json()

    response = client.post(f"/projects/{created['id']}/validate")

    assert response.status_code == 200
    assert response.json()["validation_status"] == "invalid"


def test_validate_missing_project_returns_404(client):
    response = client.post("/projects/does-not-exist/validate")

    assert response.status_code == 404


def test_list_projects_hides_entries_whose_root_path_vanished(client, tmp_path):
    """A-26: `ensure_for_path` creates a Project per autonomous objective
    and never removes one — measured 66 rows, most pointing at vanished
    `pytest-of-*` temp dirs. GET /projects (the real picker's data source,
    workspace-center.tsx/project-panel.tsx) shouldn't list dead entries,
    even though this has no access consequence (validation revalidates on
    use, not on listing)."""
    gone = tmp_path / "gone"
    gone.mkdir()
    dead = client.post("/projects", json={"name": "Dead", "root_path": str(gone)}).json()
    client.post(f"/projects/{dead['id']}/validate")
    alive = client.post("/projects", json={"name": "Alive", "root_path": str(tmp_path)}).json()
    client.post(f"/projects/{alive['id']}/validate")
    gone.rmdir()

    response = client.get("/projects")

    assert [p["id"] for p in response.json()] == [alive["id"]]
    # The stale row still exists (this is presentation-only, not deletion)
    # and still reports its last-known "valid" status.
    assert client.get(f"/projects/{dead['id']}").json()["validation_status"] == "valid"


def test_reenregistrer_un_dossier_rend_la_fiche_existante(client, tmp_path):
    """2026-09-30 : le lien de l'Assistant vit dans le navigateur ; perdu,
    l'opérateur réenregistre son dossier — et obtenait une seconde fiche
    au même chemin, non validée, à côté de la première."""
    dossier = tmp_path / "ws"
    dossier.mkdir()
    premiere = client.post("/projects", json={"name": "ws", "root_path": str(dossier)}).json()
    seconde = client.post(
        "/projects", json={"name": "autre nom", "root_path": str(dossier / ".." / "ws")}).json()

    assert seconde["id"] == premiere["id"]
    assert [p["id"] for p in client.get("/projects").json()
            if p.get("root_path") == str(dossier)] == [premiere["id"]]
