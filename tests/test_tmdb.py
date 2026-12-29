from mediafusion.enrichment import choose_exact_candidate
from mediafusion.providers.tmdb import TMDBCandidate

def candidate(tmdb_id,title,year):
    return TMDBCandidate(tmdb_id,title,"movie",year,"overview","/poster.jpg","/backdrop.jpg")

def test_tmdb_requires_exact_title_and_year():
    rows=[candidate(1,"示例电影",2022),candidate(2,"示例电影",2024)]
    assert choose_exact_candidate("示例电影",2024,rows).tmdb_id==2
    assert choose_exact_candidate("示例电影",2023,rows) is None

def test_tmdb_without_year_rejects_ambiguous_years():
    rows=[candidate(1,"示例电影",2022),candidate(2,"示例电影",2024)]
    assert choose_exact_candidate("示例电影",None,rows) is None

def test_tmdb_normalizes_compatibility_characters():
    rows=[candidate(7,"ＡＢＣ：电影",2021)]
    assert choose_exact_candidate("ABC 电影",2021,rows).tmdb_id==7
