import pytest

from mediafusion.tvbox_config import parse_tvbox_config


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
    assert "不会执行第三方代码" in sites[1].reason
    assert sites[2].adapter == "live"


def test_comment_markers_inside_json_strings_are_preserved():
    sites = parse_tvbox_config('{"sites":[{"key":"a","name":"https://a//b","type":1,"api":"https://a/api"}]}')
    assert sites[0].name == "https://a//b"


def test_invalid_config_is_rejected():
    with pytest.raises(ValueError, match="sites"):
        parse_tvbox_config('{"spider":"x"}')


from mediafusion.tvbox_persistence import parse_tvbox_document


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
    assert document["spider_url"] == "https://example.org/spider.jar"
    csp = document["sites"][1]
    assert csp["jar_url"] == "https://example.org/spider.jar"
    assert csp["ext_json"] == '{"token": "x"}'
    assert csp["quick_search"] is True
    assert csp["supported"] is False
