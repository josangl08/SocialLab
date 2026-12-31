"""`GET /api/stories` entrega las secuencias con la forma de `Post` que lee la interfaz."""

from tests.test_story_routes import ACCOUNT_ID, _seq_row
from tests.test_story_routes import env as env  # noqa: F401


def test_cada_secuencia_lleva_sus_pantallas_en_content_structure(env) -> None:
    client, db = env
    db.store["posts"] = [_seq_row(post_id=101)]
    response = client.get(f"/api/stories?account_id={ACCOUNT_ID}")

    assert response.status_code == 200
    sequence = response.json()["sequences"][0]
    structure = sequence["content_structure"]
    assert [frame["index"] for frame in structure["frames"]] == [1, 2]
    assert structure["topic"] == "Satok"
    assert structure["delivery"] == "instagram"
    assert sequence["instagram_account_id"] == ACCOUNT_ID
