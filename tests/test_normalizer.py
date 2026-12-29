from mediafusion.normalizers import normalize_title

def test_normalize_title():
    assert normalize_title("流浪地球 2（4K）") == normalize_title("流浪地球-2")
