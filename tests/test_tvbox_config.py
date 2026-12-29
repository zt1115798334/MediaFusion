import pytest
import zipfile

from mediafusion.spider_inspector import inspect_spider_jar_file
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
    assert "不会执行第三方代码" in sites[1].reason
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
    assert document["spider_url"] == "https://example.org/spider.jar"
    csp = document["sites"][1]
    assert csp["jar_url"] == "https://example.org/spider.jar"
    assert csp["ext_json"] == '{"token": "x"}'
    assert csp["quick_search"] is True
    assert csp["supported"] is False


def _make_test_jar(path, class_entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in class_entries.items():
            archive.writestr(name, data)


def test_spider_jar_inspector_identifies_pc_candidate(tmp_path):
    jar = tmp_path / "candidate.jar"
    _make_test_jar(jar, {
        "com/github/catvod/spider/Demo.class":
            b"fake-class com/github/catvod/crawler/Spider",
    })
    result = inspect_spider_jar_file(jar, "csp_Demo")
    assert result["compatibility"] == "pc_candidate"
    assert result["expected_class_found"] is True
    assert result["executed"] is False


def test_spider_jar_inspector_detects_android_runtime_dependency(tmp_path):
    jar = tmp_path / "android.jar"
    _make_test_jar(jar, {
        "com/github/catvod/spider/Demo.class":
            b"fake-class com/github/catvod/crawler/Spider android/content/Context",
    })
    result = inspect_spider_jar_file(jar, "csp_Demo")
    assert result["compatibility"] == "android_host_required"
    assert result["android_references"] == ["android"]


def test_spider_jar_inspector_reports_missing_class(tmp_path):
    jar = tmp_path / "missing.jar"
    _make_test_jar(jar, {"other/Spider.class": b"not the expected class"})
    result = inspect_spider_jar_file(jar, "csp_Demo")
    assert result["compatibility"] == "class_not_found"
    assert result["expected_class_found"] is False


def test_spider_jar_inspector_rejects_non_zip(tmp_path):
    jar = tmp_path / "invalid.jar"
    jar.write_bytes(b"not a zip")
    with pytest.raises(zipfile.BadZipFile):
        inspect_spider_jar_file(jar, "csp_Demo")


def test_json_comment_parser_preserves_escaped_quotes_before_comment_markers():
    raw = '{"sites":[{"key":"a","name":"a\\"//b","type":1,"api":"https://example.org/api"}]}'
    sites = parse_tvbox_config(raw)
    assert sites[0].name == 'a"//b'


def test_json_parser_strips_utf8_bom():
    raw = '\ufeff{"sites":[{"key":"a","name":"A","type":1,"api":"https://example.org/api"}]}'
    assert parse_tvbox_config(raw)[0].name == "A"
