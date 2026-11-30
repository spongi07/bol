from datetime import datetime, timedelta, timezone

from dealradar import cli
from dealradar.config import Config
from dealradar.models import Deal
from dealradar.pepper import feeds
from dealradar.render import site
from dealradar.store import Store
from tests.helpers import RSS

FUTURE = datetime.now(timezone.utc) + timedelta(days=5)


def _deal(**kw):
    base = dict(source="lidl", product_id="100407011", title="PHILIPS Airfryer 4,2 L NA229/00",
                url="https://www.lidl.nl/p/philips-airfryer/p100407011", price=49.99, old_price=83.99,
                discount_pct=40, images=["https://www.lidl.nl/assets/a.jpg"], end=FUTURE)
    base.update(kw)
    return Deal(**base)


def test_site_build(tmp_path):
    content = tmp_path / "content"
    content.mkdir()
    (content / "gids.md").write_text(
        "---\ntitle: Beste airfryer\n---\nEigen **tekst** met [link](https://example.com).\n\n"
        "- punt een\n\n[[product lidl:100407011]]\n[[product bol:123]]\n",
        encoding="utf-8",
    )
    cfg = Config()
    cfg.site.content_dir = str(content)
    cfg.site.output_dir = str(tmp_path / "site")
    cfg.site.lidl_deeplink_template = "https://tc.tradetracker.net/?c=1&m=12&a=2&r={subid}&u={path}"
    store = Store(":memory:")
    store.upsert_deals([_deal(), _deal(source="bol", product_id="123", url="https://www.bol.com/nl/nl/p/x/123/")])
    out = site.build(cfg, store)
    page = (out / "gids.html").read_text(encoding="utf-8")
    assert "<strong>tekst</strong>" in page and "<li>punt een</li>" in page
    assert "https://tc.tradetracker.net/?c=1&amp;m=12&amp;a=2&amp;r=gids&amp;u=%2Fp%2Fphilips-airfryer%2Fp100407011" in page
    assert 'rel="sponsored nofollow noopener"' in page and "Bekijk op Lidl" in page
    assert "partner.bol.com" not in page  # no bol site id yet: bol products are left out
    assert "affiliatelinks" in page
    home = (out / "index.html").read_text(encoding="utf-8")
    assert "gids.html" in home and "Actuele prijsdalingen" in home


def test_site_hides_price_of_ended_deal(tmp_path):
    cfg = Config()
    html = site.product_box(_deal(end=datetime.now(timezone.utc) - timedelta(days=1)), cfg, "nu")
    assert "afgelopen" in html and "€49,99" not in html


def test_cli_drafts_and_mark(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.toml").write_text('data_dir = "data"\nout_dir = "out"\n', encoding="utf-8")
    store = Store(tmp_path / "data" / "dealradar.sqlite")
    store.upsert_deals([_deal(), _deal(product_id="2", title="Silvercrest melkopschuimer", price=19.99,
                                       old_price=35.99, discount_pct=44)])
    store.upsert_threads(feeds.parse_rss(RSS))
    store.close()

    assert cli.main(["drafts"]) == 0
    out = capsys.readouterr().out
    assert "2 concepten: 1 waarschijnlijk al op Pepper" in out
    html = (tmp_path / "out" / "review.html").read_text(encoding="utf-8")
    assert "Philips Airfryer 4,2 L NA229/00 voor €49,99 @ Lidl" in html
    assert "Waarschijnlijk al op Pepper" in html

    assert cli.main(["mark", "lidl:2", "posted", "--url", "https://nl.pepper.com/aanbiedingen/x-1"]) == 0
    cli.main(["drafts"])
    assert "1 concepten" in capsys.readouterr().out

    assert cli.main(["check", "Philips airfryer NA229/00", "--price", "49.99"]) == 2
    assert "DUBBEL" in capsys.readouterr().out
