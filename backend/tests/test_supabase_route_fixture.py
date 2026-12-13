"""Tests de especificación para el doble de Supabase inyectado en rutas (requisito 6)."""

from tests.conftest import MOCK_POSTS, MOCK_TEMPLATES, USER_ID


def test_route_filters_posts_by_current_user(client, mock_supabase_client):
    """GET /api/posts solo devuelve filas cuyo user_id coincide con el usuario actual."""
    mock_supabase_client.store["posts"] = [
        {
            "id": 1,
            "user_id": USER_ID,
            "content": "Publicación propia",
            "post_type": "post",
            "status": "draft",
            "created_at": "2026-12-01T10:00:00Z",
        },
        {
            "id": 2,
            "user_id": "other-user-uuid",
            "content": "Publicación de otro usuario",
            "post_type": "post",
            "status": "draft",
            "created_at": "2026-12-01T11:00:00Z",
        },
    ]

    response = client.get("/api/posts")

    assert response.status_code == 200
    rows = response.json()
    assert [row["id"] for row in rows] == [1]
    assert [row["user_id"] for row in rows] == [USER_ID]


def test_route_filters_templates_and_denies_other_user_by_id(client, mock_supabase_client):
    """GET /templates/ y GET /templates/{id} filtran por eq('user_id', current_user.id)."""
    mock_supabase_client.store["templates"] = [
        {
            "id": 10,
            "user_id": USER_ID,
            "name": "Plantilla propia",
            "description": None,
            "category_id": None,
            "instagram_account_id": None,
            "image_url": None,
            "selection_rules": {},
            "template_config": {},
            "priority": 50,
            "is_active": True,
            "use_count": 0,
            "created_at": "2026-12-01T10:00:00Z",
            "updated_at": "2026-12-01T10:00:00Z",
        },
        {
            "id": 20,
            "user_id": "other-user-uuid",
            "name": "Plantilla ajena",
            "description": None,
            "category_id": None,
            "instagram_account_id": None,
            "image_url": None,
            "selection_rules": {},
            "template_config": {},
            "priority": 50,
            "is_active": True,
            "use_count": 0,
            "created_at": "2026-12-01T10:00:00Z",
            "updated_at": "2026-12-01T10:00:00Z",
        },
    ]

    list_res = client.get("/templates/")
    own_res = client.get("/templates/10")
    other_res = client.get("/templates/20")

    assert list_res.status_code == 200
    assert [row["id"] for row in list_res.json()] == [10]
    assert own_res.status_code == 200
    assert own_res.json()["id"] == 10
    assert other_res.status_code == 404


def test_route_delete_other_users_post_does_not_remove_it(client, mock_supabase_client):
    """DELETE /api/posts/{id} de otro usuario devuelve 404 y deja intacta su fila."""
    mock_supabase_client.store["posts"] = [
        {"id": 1, "user_id": USER_ID, "media_url": None},
        {"id": 2, "user_id": "other-user-uuid", "media_url": None},
    ]

    response = client.delete("/api/posts/2")

    assert response.status_code == 404
    assert [row["id"] for row in mock_supabase_client.store["posts"]] == [1, 2]


def test_route_insert_step1_inserts_rows_via_routes(client, mock_supabase_client):
    """Inserta filas a través de rutas para comprobar que no persisten en el test siguiente."""
    assert len(mock_supabase_client.store["templates"]) == len(MOCK_TEMPLATES)

    tmpl_res = client.post("/templates/", json={"name": "plantilla-temporal-aislamiento"})
    cat_res = client.post(
        "/templates/categories", params={"name": "categoria-temporal-aislamiento"}
    )

    assert tmpl_res.status_code == 200
    assert cat_res.status_code == 200
    assert len(mock_supabase_client.store["templates"]) == len(MOCK_TEMPLATES) + 1
    assert any(
        row["name"] == "plantilla-temporal-aislamiento"
        for row in mock_supabase_client.store["templates"]
    )
    assert len(mock_supabase_client.store["template_categories"]) == 1


def test_route_insert_step2_next_test_starts_with_initial_data(client, mock_supabase_client):
    """El test posterior a una inserción por ruta parte con los datos iniciales."""
    assert mock_supabase_client.store["templates"] == MOCK_TEMPLATES
    assert mock_supabase_client.store["posts"] == MOCK_POSTS

    cat_res = client.get("/templates/categories/list")

    assert cat_res.status_code == 200
    assert cat_res.json() == []


def test_route_insert_without_explicit_db_fixture_step1(client):
    """Incluso sin pedir mock_supabase_client, la inserción por ruta no contamina al siguiente test."""
    res = client.post("/templates/", json={"name": "plantilla-sin-fixture-explicita"})
    assert res.status_code == 200


def test_route_insert_without_explicit_db_fixture_step2(mock_supabase_client):
    """Tras el test anterior sin fixture explícita, los datos iniciales siguen limpios."""
    assert mock_supabase_client.store["templates"] == MOCK_TEMPLATES
    assert not any(
        row.get("name") == "plantilla-sin-fixture-explicita"
        for row in mock_supabase_client.store["templates"]
    )


def test_route_delete_step1_removes_row_via_route(client, mock_supabase_client):
    """Borra la fila inicial de posts a través de DELETE /api/posts/{id}."""
    mock_supabase_client.store["posts"][0]["id"] = 1

    res = client.delete("/api/posts/1")

    assert res.status_code == 204
    assert mock_supabase_client.store["posts"] == []


def test_route_delete_step2_next_test_restores_initial_posts(mock_supabase_client):
    """El test posterior a un borrado por ruta recupera MOCK_POSTS intacto."""
    assert mock_supabase_client.store["posts"] == MOCK_POSTS
    assert mock_supabase_client.store["templates"] == MOCK_TEMPLATES
