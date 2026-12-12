from sample_crm.collection_crm.analytics import Window


def test_utc_conversion():
    window = Window.model_validate({"start": "2026-02-02", "end": "2026-02-03"})
    assert window.parameters()["end"].isoformat() == "2026-02-02T18:30:00+00:00"
