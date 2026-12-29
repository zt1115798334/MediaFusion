import pytest
from mediafusion.tvbox_config import parse_tvbox_config
from mediafusion.tvbox_persistence import parse_tvbox_document


def test_parse_tvbox_config_with_comments_and_trailing_commas():
    raw = '''
    {
      // shared TVBox config
      "spider": "./spider.jar",
      "sites": [
        {"key":"cms","name":"标准站","type":1,"api":"https://example.org/api.php",},
        {"key":"sp","name":"饭太硬 Spider","type":3,"api":"csp_Demo","searchable":1},
        {"key":"live","name":"直播","type":0,"api":"https://example.org/live.txt"}
      ],
    }
    '''
    sites = parse_tvbox_config(raw)
    assert len(sites) == 3
    assert sites[0].supported is True
    assert sites[0].adapter == "maccms_json"
    assert sites[1].supported is False
    assert sites[1].adapter == "tvbox_spider"
    assert "客户端 Spider" in sites[1].reason
    assert sites[2].adapter == "live"


def test_comment_markers_inside_json_strings_are_preserved():
    sites = parse_tvbox_config('{"sites":[{"key":"a","name":"https://a//b","type":1,"api":"https://a/api"}]}')
    assert sites[0].name == "https://a//b"


def test_invalid_config_is_rejected():
    with pytest.raises(ValueError, match="sites"):
        parse_tvbox_config('{"spider":"x"}')



def test_persistable_document_keeps_spider_ext_and_site_capabilities():
    document = parse_tvbox_document('''{
      "name": "饭太硬",
      "spider": "./spider.jar",
      "sites": [
        {"key":"cms","name":"CMS","type":1,"api":"https://example.org/api.php"},
        {"key":"csp","name":"CSP","type":3,"api":"csp_Test","ext":{"token":"x"},"quickSearch":1,"filterable":1}
      ]
    }''', "https://example.org/config.json")
    assert document["config_name"] == "饭太硬"
    csp = document["sites"][1]
    assert "jar_url" not in csp
    assert csp["ext_json"] == '{"token": "x"}'
    assert csp["quick_search"] is True
    assert csp["supported"] is False


def test_json_comment_parser_preserves_escaped_quotes_before_comment_markers():
    raw = '{"sites":[{"key":"a","name":"a\\"//b","type":1,"api":"https://example.org/api"}]}'
    sites = parse_tvbox_config(raw)
    assert sites[0].name == 'a"//b'


def test_json_parser_strips_utf8_bom():
    raw = '\ufeff{"sites":[{"key":"a","name":"A","type":1,"api":"https://example.org/api"}]}'
    assert parse_tvbox_config(raw)[0].name == "A"


def test_tvbox_config_sync_tracks_added_and_removed_sites(tmp_path, monkeypatch):
    import asyncio
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from mediafusion import tvbox_sync
    from mediafusion.database import Base
    from mediafusion.models import Source, TVBoxConfig, TVBoxSiteConfig

    engine = create_engine(f"sqlite:///{tmp_path / 'tvbox-sync.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    site_a = {"key":"a","name":"A","site_type":1,"api":"https://example.org/a","adapter":"maccms_json","supported":True,"reason":"ok","searchable":True,"quick_search":False,"filterable":False,"ext_json":None,"raw_json":"{}"}
    site_b = {"key":"b","name":"B","site_type":1,"api":"https://example.org/b","adapter":"maccms_json","supported":True,"reason":"ok","searchable":True,"quick_search":False,"filterable":False,"ext_json":None,"raw_json":"{}"}
    site_c = {"key":"c","name":"C","site_type":1,"api":"https://example.org/c","adapter":"maccms_json","supported":True,"reason":"ok","searchable":True,"quick_search":False,"filterable":False,"ext_json":None,"raw_json":"{}"}
    docs = iter([{"config_name":"one","sites":[site_a,site_b]},{"config_name":"two","sites":[site_a,site_c]}])
    async def fake_fetch(*args, **kwargs):
        return next(docs)
    monkeypatch.setattr(tvbox_sync, "fetch_tvbox_document", fake_fetch)
    with factory() as session:
        config = TVBoxConfig(config_url="https://example.org/config.json", sync_enabled=True)
        session.add(config)
        session.commit()
        first = asyncio.run(tvbox_sync.sync_config(session, config.id))
        assert len(first["created"]) == 2
        second = asyncio.run(tvbox_sync.sync_config(session, config.id))
        assert len(second["created"]) == 1
        assert len(second["removed"]) == 1
        rows = session.scalars(select(TVBoxSiteConfig).order_by(TVBoxSiteConfig.site_key)).all()
        assert {row.site_key: row.present for row in rows} == {"a": True, "b": False, "c": True}
        assert session.scalar(select(Source).where(Source.base_url == site_b["api"])) is not None
    engine.dispose()
