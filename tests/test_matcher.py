from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from mediafusion.database import Base
from mediafusion.deduplication import find_match
from mediafusion.models import Media

def test_match_requires_same_year_and_type():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Media(title="测试电影",normalized_title="测试电影",media_type="movie",year=2024))
        session.commit()
        assert find_match(session,"测试电影","movie",2024).media is not None
        assert find_match(session,"测试电影","movie",2025).media is None
        assert find_match(session,"测试电影","tv",2024).media is None
