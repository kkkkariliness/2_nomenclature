from app.manager_rc3 import create_manager
from core.supplier import read_split
from core.supplier_rc3 import SupplierRC3
from test_manager import (form_data, test_batch_roundtrip as batch,
                          test_select_second as second, test_review_and_invalid_input as invalid)


def test_rc3_manager():
    client = create_manager().test_client()
    assert "RC3" in client.get("/").get_data(as_text=True)
    model = SupplierRC3(read_split("train"))
    for item in read_split("validation"):
        q = item["query"]
        _, data = form_data(client.post("/", data={"query": q}))
        assert data["edit0"] == model.recommend(q)[0].text
    batch(client)
    second(client)
    invalid(client)
