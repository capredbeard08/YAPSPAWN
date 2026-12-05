def test_core_imports():
    from app.main import app
    from app.worker import process_job
    assert app.title == "YAPSPAWN"
    assert callable(process_job)
