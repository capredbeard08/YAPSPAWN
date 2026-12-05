from app.intelligence import creator_score
def test_creator_score_is_bounded():
    assert 0 <= creator_score({"metadata_json":{"followers":100000,"live":{"viewers":5000}}}) <= 100
def test_creator_score_empty():
    assert creator_score({"metadata_json":{}}) == 0
