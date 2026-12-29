from sqlalchemy import create_engine, inspect, text
from mediafusion import database

def test_init_db_adds_metadata_columns_to_existing_sqlite(tmp_path, monkeypatch):
    database_file = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{database_file}")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE media (id INTEGER PRIMARY KEY, title VARCHAR(500) NOT NULL, "
            "normalized_title VARCHAR(500) NOT NULL, media_type VARCHAR(20) NOT NULL, "
            "year INTEGER, tmdb_id INTEGER, overview TEXT, poster_path VARCHAR(1024), "
            "backdrop_path VARCHAR(1024), created_at DATETIME)"
        ))
        connection.execute(text(
            "INSERT INTO media (id,title,normalized_title,media_type) "
            "VALUES (1,'旧片名','旧片名','movie')"
        ))
    monkeypatch.setattr(database, "engine", engine)
    database.init_db()
    columns = {column["name"] for column in inspect(engine).get_columns("media")}
    assert {"director", "cast", "genres", "vote_average", "enrichment_status"} <= columns
    with engine.connect() as connection:
        row = connection.execute(text("SELECT title,enrichment_status FROM media WHERE id=1")).one()
    assert row.title == "旧片名"
    assert row.enrichment_status == "pending"
    engine.dispose()
