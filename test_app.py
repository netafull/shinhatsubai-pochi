"""新発売ポチのテスト。ネットワーク不要。実データ（data/products.json）で確認する。

実行: .venv/bin/python -m unittest test_app
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

os.environ.setdefault("REFERENCE_DATE", "2026-11-18")  # データ内の最新日を「今日」にする

import app as appmod  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
import aggregate as aggmod  # noqa: E402
import date_range  # noqa: E402


class StoreTest(unittest.TestCase):
    def test_products_loaded(self):
        self.assertGreater(len(appmod.STORE.products), 0)

    def test_all_products_have_launch_date(self):
        for p in appmod.STORE.products:
            self.assertTrue(appmod._is_date(p["launch_date"]))

    def test_genres_are_six(self):
        self.assertEqual([slug for slug, _ in appmod.GENRES],
                         ["conbini", "fastfood", "cupmen", "cafe", "sushi", "famires"])
        for slug, _name in appmod.GENRES:
            self.assertGreater(len(appmod.STORE.genre_products(slug)), 0)

    def test_reference_date_from_env(self):
        self.assertEqual(appmod.reference_date(), datetime.date(2026, 11, 18))


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = appmod.app.test_client()

    def test_top(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        text = r.get_data(as_text=True)
        self.assertIn("今日発売", text)
        self.assertIn("今週発売", text)
        self.assertIn("先週発売", text)

    def test_date_page(self):
        newest = appmod.STORE.dates[0]
        r = self.client.get("/date/%s/" % newest)
        self.assertEqual(r.status_code, 200)

    def test_date_page_404_for_empty_date(self):
        r = self.client.get("/date/2020-01-01/")
        self.assertEqual(r.status_code, 404)

    def test_genre_page(self):
        self.assertEqual(self.client.get("/genre/conbini/").status_code, 200)
        key = next(iter(appmod.STORE.chains))
        self.assertEqual(self.client.get("/chain/%s/" % key).status_code, 200)

    def test_unknown_pages_404(self):
        self.assertEqual(self.client.get("/genre/nope/").status_code, 404)
        self.assertEqual(self.client.get("/chain/nope-nope/").status_code, 404)

    def test_tax_label_shown(self):
        text = self.client.get("/genre/cupmen/").get_data(as_text=True)
        self.assertIn("（税抜）", text)  # カップ麺は税抜のみのデータ
        text = self.client.get("/genre/conbini/").get_data(as_text=True)
        self.assertIn("（税込）", text)

    def test_sitemap_and_robots(self):
        self.assertEqual(self.client.get("/sitemap.xml").status_code, 200)
        self.assertEqual(self.client.get("/robots.txt").status_code, 200)


def _product(**kw):
    """テスト用の最小の商品データ。"""
    base = {"site": "conbini", "site_name": "コンビニポチ", "site_url": "https://conbini.netaful.jp",
            "chain": "seven", "chain_name": "セブン-イレブン", "product_id": "1", "name": "テスト弁当",
            "category": None, "price": 213.84, "price_max": None, "price_tax": "incl", "price_note": None,
            "description": None, "region_text": None, "launch_date": "2026-11-18",
            "url": "https://conbini.netaful.jp/items/seven-1.html", "review_url": None, "review_title": None}
    base.update(kw)
    return base


class CategoryIconTest(unittest.TestCase):
    def _sample(self, site):
        return dict(next(p for p in appmod.STORE.products if p["site"] == site))

    def test_conbini_onigiri_icon(self):
        p = self._sample("conbini")
        p["category"] = "おにぎり"
        text = appmod._product_card(p)
        self.assertIn("/static/icons/cat/onigiri.svg", text)
        self.assertIn('class="sh-cat-icon"', text)
        self.assertTrue(text.startswith('<li class="ms-card"><img class="sh-cat-icon"'))

    def test_cupmen_icon_regardless_of_category(self):
        p = self._sample("cupmen")
        p["category"] = None
        self.assertIn("/static/icons/cat/cupnoodle.svg", appmod._product_card(p))

    def test_fallback_icon_when_not_guessed(self):
        # 推定できない商品も空にせず「その他」を出す（2026-12-17）
        p = self._sample("conbini")
        p["category"] = None
        p["name"] = "ロングタオル　ブラック"  # 名前から推定できない商品
        text = appmod._product_card(p)
        self.assertIn("/static/icons/cat/other.svg", text)
        self.assertIn('alt="その他"', text)
        self.assertNotIn('<span class="ms-chip">その他</span>', text)
        p["category"] = "未登録カテゴリ"
        p["name"] = "手巻おにぎり　鮭"  # 対応表にないカテゴリーは名前で推定する
        self.assertIn("/static/icons/cat/onigiri.svg", appmod._product_card(p))
        p["site"] = "cafe"  # 推定の対象外のサイトでも空にしない
        self.assertIn("/static/icons/cat/other.svg", appmod._product_card(p))

    def test_every_product_has_icon(self):
        for p in appmod.STORE.products:
            self.assertIn('class="sh-cat-icon"', appmod._product_card(p), p["name"])

    def test_guess_icon_from_name_when_no_category(self):
        p = self._sample("conbini")
        p["category"] = None
        p["name"] = "手巻おにぎり　炭火焼紅しゃけ"
        text = appmod._product_card(p)
        self.assertIn("/static/icons/cat/onigiri.svg", text)
        self.assertIn('alt="おにぎり"', text)
        self.assertNotIn('<span class="ms-chip">おにぎり</span>', text)  # 推定はカテゴリー名として出さない

    def test_guess_rules(self):
        cases = [
            ("手巻寿司　まぐろたたき巻", "conbini", "sushi"),
            ("焼きさば御飯（もち麦）", "conbini", "bento"),
            ("町中華の鉄鍋炒めチャーハン", "conbini", "bento"),
            ("焼きそばパン　マヨネーズ入", "conbini", "bread"),
            ("ボルドー産赤ワイン仕立てのデミソースハンバーグ弁当", "conbini", "bento"),
            ("おにぎり浅草宿六監修　こだわり味噌の豚汁", "conbini", "soup"),
            ("広島県産牡蠣のカキフライ3個（タルタルソース）", "sushi", "sozai"),
            ("サラダ軍艦", "sushi", "sushi"),
            ("炙り牛タン", "sushi", "sushi"),
            ("横浜家系ラーメン", "sushi", "noodles"),
            ("森永製菓　パキパリおっとっと　サワークリームオニオン味", "conbini", "snack"),
            ("純米酒 晴雲", "sushi", "alcohol"),
            ("松茸あんかけ茶碗蒸し", "sushi", "soup"),
            ("えびブロッコリーサラダ", "sushi", "salad"),
            ("サラダ軍艦", "sushi", "sushi"),
            ("紫キャベツの酢漬け", "sushi", "salad"),
            ("辛ラーメン専用 追いシャリ", "sushi", "sushi"),
            ("つぶあんぱん", "conbini", "bread"),
            ("ロールキャベツ", "conbini", "sozai"),
            ("蜜芋オレ ～種子島産安納芋使用～", "cafe", "drink"),
            # 2026-12-17 追加（本番でアイコンが空だった商品）
            ("手仕込大きいとん勝つカレー", "fastfood", "curry"),
            ("かぼちゃと冬野菜スープカレー", "fastfood", "curry"),
            ("4種のチーズカレーパン", "fastfood", "bread"),
            ("カレーまん", "conbini", "chukaman"),
            ("大盛カレーうどん", "conbini", "noodles"),
            ("やみつき！ カレーシーチキン まぜうどん", "sushi", "noodles"),
            ("濃厚デミたまチーズバーガ―", "conbini", "sandwich"),
            ("豚玉あんかけ飯", "conbini", "bento"),
            ("鹿児島名物　鶏飯（桜島どりむね肉使用）", "conbini", "bento"),
            ("ブリトータコスミートサルサチーズ", "conbini", "sandwich"),
            ("Uchi Café×Mrs. GREEN APPLE　ノエルフロマージュ", "conbini", "sweets"),
            ("ノエルルージュ", "conbini", "sweets"),
            ("徳島産業　クレームブリュレ", "conbini", "sweets"),
            ("北海道いちごソフト", "conbini", "ice"),
            ("ソフトフランス", "conbini", "bread"),
            ("ホランディア　プレミアムノンアルコール", "conbini", "drink"),
            ("ノンアルコールビール", "conbini", "drink"),
            ("キャラメルバナナスプリット", "famires", "sweets"),
        ]
        for name, site, want in cases:
            self.assertEqual(appmod.guess_icon(name, site), want, name)

    def test_famires_loaded_with_tax_included_price(self):
        fam = [p for p in appmod.STORE.products if p["site"] == "famires"]
        self.assertGreater(len(fam), 0)
        for p in fam:
            self.assertEqual(p["site_name"], "ファミレスポチ")
            self.assertEqual(p["price_tax"], "incl")
            self.assertIsInstance(p["price"], int)
            self.assertTrue(p["url"].startswith("https://famires.netaful.jp/items/"))
        # 開始日のある商品だけ載る。ジョナサンは開始日を取らない(記録開始日だけ)ので載らない。
        # チェーンは増えていくので「デニーズだけ」とは決めない(2026-11-23 ココス等の追加で落ちた)
        self.assertNotIn("jonathan", {p["chain"] for p in fam})
        self.assertEqual(appmod.GENRE_NAMES["famires"], "ファミレス")

    def test_famires_icon_guess(self):
        cases = [("味噌らぁ麺・改～五重の味噌", "noodles"), ("おいもプリン", "sweets"),
                 ("蜜いものブリュレパンケーキ（パンケーキ4枚）", "sweets"), ("蜜いものキャラメリゼ～バニラアイス添え", "sweets"),
                 ("さつまいもアイスとあずきの白蜜ゼリー", "sweets")]
        for name, want in cases:
            p = self._sample("famires")
            p["category"] = None
            p["name"] = name
            self.assertEqual(appmod._category_icon(p)[0], want, name)
        p = self._sample("famires")
        p["category"] = None
        p["name"] = "ニラともやしのシャキシャキ焼き"
        self.assertEqual(appmod._category_icon(p)[0], "other")  # 決まらないものは「その他」
        for name in ("蜜いものパルフェ", "蜜いものザ・サンデー～紅天使使用"):  # 2026-11-23 規則に追加（オーナー判断）
            p["name"] = name
            self.assertEqual(appmod._category_icon(p)[0], "sweets", name)

    def test_famires_in_feed(self):
        f = appmod.build_feed(datetime.date(2026, 10, 28), generated="2026-10-28T10:00:00+09:00")
        fam = [i for i in f["items"] if i["source"] == "famires"]
        self.assertGreater(len(fam), 0)
        for i in fam:
            self.assertEqual(i["source_name"], "ファミレスポチ")
            self.assertEqual(i["brand"], "デニーズ")
            self.assertTrue(i["id"].startswith("famires:dennys-"))
            if i["icon"]:
                self.assertTrue(i["icon"].startswith("https://shinhatsubai.netaful.jp/static/icons/cat/"))
        self.assertTrue(any(i["icon"] for i in fam))

    def test_guess_labels_cover_all_slugs(self):
        base = os.path.join(os.path.dirname(appmod.__file__), "static", "icons", "cat")
        for slug in appmod.ICON_LABELS:
            self.assertTrue(os.path.isfile(os.path.join(base, slug + ".svg")), slug)

    def test_mapped_icon_files_exist(self):
        slugs = {s for m in appmod.CATEGORY_ICONS.values() for s in m.values()} | {"cupnoodle"}
        base = os.path.join(os.path.dirname(appmod.__file__), "static", "icons", "cat")
        for slug in slugs:
            self.assertTrue(os.path.isfile(os.path.join(base, slug + ".svg")), slug)


class FloatPriceTest(unittest.TestCase):
    def test_float_price_kept_and_rendered(self):
        p, reason = appmod.ProductStore._validate(_product())
        self.assertIsNone(reason)
        self.assertEqual(p["price"], 213.84)
        html_text = appmod._price_html(p)
        self.assertIn("213円", html_text)  # 表示は切り捨て（データは 213.84 のまま）
        self.assertIn("（税込）", html_text)

    def test_integral_float_becomes_int_with_separator(self):
        p, _ = appmod.ProductStore._validate(_product(price=1234.0))
        self.assertEqual(p["price"], 1234)
        self.assertIsInstance(p["price"], int)
        self.assertIn("1,234円", appmod._price_html(p))

    def test_bool_price_rejected(self):
        p, _ = appmod.ProductStore._validate(_product(price=True))
        self.assertIsNone(p["price"])

    def test_real_data_has_float_incl_price(self):
        self.assertTrue(any(isinstance(p["price"], float) and p["price_tax"] == "incl"
                            for p in appmod.STORE.products))


class RegionLabelTest(unittest.TestCase):
    def test_label_only_for_duplicated_groups(self):
        a = _product(product_id="1", region_text="中国")
        b = _product(product_id="2", region_text="四国")
        c = _product(product_id="3", name="別の弁当", region_text="北海道")
        out = appmod._cards([a, b, c])
        self.assertIn('<span class="region">中国</span>', out)
        self.assertIn('<span class="region">四国</span>', out)
        self.assertNotIn("北海道", out)  # 重複していない商品には付けない

    def test_long_region_truncated(self):
        a = _product(product_id="1", region_text="あ" * 20)
        b = _product(product_id="2", region_text="い")
        out = appmod._cards([a, b])
        self.assertIn("あ" * 12 + "…", out)
        self.assertNotIn("あ" * 13, out)

    def test_empty_region_shows_nothing(self):
        a = _product(product_id="1", region_text=None)
        b = _product(product_id="2", region_text="四国")
        out = appmod._cards([a, b])
        self.assertEqual(out.count('class="region"'), 1)


class FeedTest(unittest.TestCase):
    def test_feed_shape_and_window(self):
        ref = datetime.date(2026, 11, 18)
        f = appmod.build_feed(ref, generated="2026-11-18T10:00:00+09:00")
        self.assertEqual(f["version"], 1)
        self.assertEqual(f["site"], "shinhatsubai")
        self.assertGreater(len(f["items"]), 0)
        self.assertLessEqual(len(f["items"]), 50)
        dates = [i["date"] for i in f["items"]]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertTrue(all("2026-11-15" <= d <= "2026-11-18" for d in dates))
        self.assertEqual(len({i["id"] for i in f["items"]}), len(f["items"]))
        for i in f["items"]:
            self.assertIn(i["source"], ("conbini", "fastfood", "cafe", "sushi", "cupmen", "famires"))
            self.assertTrue(i["url"].startswith("https://"))
            self.assertIsNone(i["image"])
            self.assertTrue(i["brand"])  # チェーン名（例「スターバックス」）
            if i["icon"]:
                self.assertTrue(i["icon"].startswith("https://shinhatsubai.netaful.jp/static/icons/cat/"))

    def test_future_excluded(self):
        f = appmod.build_feed(datetime.date(2026, 1, 1))
        self.assertTrue(all(i["date"] <= "2026-01-01" for i in f["items"]))

    def test_route(self):
        r = appmod.app.test_client().get("/feed.json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["version"], 1)


class ReferenceDateTest(unittest.TestCase):
    def test_default_is_jst_date(self):
        saved = os.environ.pop("REFERENCE_DATE", None)
        try:
            expected = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
            self.assertEqual(appmod.reference_date(), expected)
        finally:
            if saved is not None:
                os.environ["REFERENCE_DATE"] = saved


class Ga4Test(unittest.TestCase):
    def test_absent_when_empty(self):
        saved = appmod.GA4_ID
        appmod.GA4_ID = ""
        try:
            text = appmod.app.test_client().get("/").get_data(as_text=True)
        finally:
            appmod.GA4_ID = saved
        self.assertNotIn("googletagmanager", text)
        self.assertNotIn("{{GA4}}", text)

    def test_present_when_set(self):
        saved = appmod.GA4_ID
        appmod.GA4_ID = "G-TEST123456"
        try:
            text = appmod.app.test_client().get("/").get_data(as_text=True)
        finally:
            appmod.GA4_ID = saved
        self.assertIn("googletagmanager.com/gtag/js?id=G-TEST123456", text)


class PriceFormatTest(unittest.TestCase):
    def test_decimal_floored(self):
        self.assertEqual(appmod._fmt_price(494.64), "494")
        self.assertEqual(appmod._fmt_price(1234), "1,234")
        self.assertEqual(appmod._fmt_price(1234.9), "1,234")


class GroupedOrderTest(unittest.TestCase):
    def test_upcoming_ascending_and_default_descending(self):
        ps = [_product(product_id=str(i), launch_date=d) for i, d in enumerate(["2026-11-30", "2026-11-23", "2026-11-25"])]
        asc = appmod._grouped_by_date(ps, ascending=True)
        self.assertLess(asc.index("/date/2026-11-23/"), asc.index("/date/2026-11-25/"))
        self.assertLess(asc.index("/date/2026-11-25/"), asc.index("/date/2026-11-30/"))
        desc = appmod._grouped_by_date(ps)
        self.assertLess(desc.index("/date/2026-11-30/"), desc.index("/date/2026-11-23/"))


# ---------- 件数の歯止め（aggregate.py） ----------
def _write_repos(root, counts, launch="2026-11-18"):
    """6リポジトリの最小の疑似データ源を作る。counts: {サイトslug: 件数}。"""
    for repo, slug, _label in aggmod.SITES:
        d = os.path.join(root, repo)
        os.makedirs(os.path.join(d, "data", "products", "c1"))
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"site_url": "https://%s.netaful.jp" % slug, "chains": [{"slug": "c1", "name": "チェーン1"}]}, f)
        for i in range(counts.get(slug, 0)):
            with open(os.path.join(d, "data", "products", "c1", "%d.json" % i), "w", encoding="utf-8") as f:
                json.dump({"chain": "c1", "product_id": str(i), "name": "商品%d" % i, "launch_date": launch,
                           "price": 100}, f, ensure_ascii=False)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _run_aggregate(repos, out, *extra, env=None):
    argv = sys.argv
    sys.argv = ["aggregate.py", "--repos", repos, "--out", out] + list(extra)
    old_env = os.environ.get("ALLOW_COUNT_DROP")
    os.environ.pop("ALLOW_COUNT_DROP", None)
    if env:
        os.environ["ALLOW_COUNT_DROP"] = env
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = aggmod.main()
    finally:
        sys.argv = argv
        os.environ.pop("ALLOW_COUNT_DROP", None)
        if old_env is not None:
            os.environ["ALLOW_COUNT_DROP"] = old_env
    return code, err.getvalue()


class CountDropTest(unittest.TestCase):
    def test_drop_below_half_detected(self):
        self.assertEqual(aggmod.find_count_drops({"a": 207}, {"a": 10}), [("a", 207, 10)])

    def test_exactly_half_is_ok_and_just_below_is_not(self):
        self.assertEqual(aggmod.find_count_drops({"a": 100}, {"a": 50}), [])
        self.assertEqual(aggmod.find_count_drops({"a": 100}, {"a": 49}), [("a", 100, 49)])

    def test_previous_under_20_is_ignored(self):
        self.assertEqual(aggmod.find_count_drops({"a": 19}, {"a": 0}), [])
        self.assertEqual(aggmod.find_count_drops({"a": 20}, {"a": 9}), [("a", 20, 9)])

    def test_site_vanishing_counts_as_zero(self):
        self.assertEqual(aggmod.find_count_drops({"a": 30}, {}), [("a", 30, 0)])

    def test_no_previous_means_no_check(self):
        self.assertEqual(aggmod.find_count_drops(None, {"a": 0}), [])

    def test_previous_file_missing_or_broken(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(aggmod.load_previous_counts(os.path.join(d, "nope.json")))
            bad = os.path.join(d, "bad.json")
            with open(bad, "w") as f:
                f.write("{broken")
            self.assertIsNone(aggmod.load_previous_counts(bad))

    def test_main_stops_and_keeps_previous_file(self):
        with tempfile.TemporaryDirectory() as d:
            repos, out = os.path.join(d, "repos"), os.path.join(d, "products.json")
            _write_repos(repos, {"conbini": 30, "sushi": 25})
            self.assertEqual(_run_aggregate(repos, out)[0], 0)  # 前回ファイルが無い: 止まらない
            before = _read(out)
            import shutil
            shutil.rmtree(repos)
            _write_repos(repos, {"conbini": 30, "sushi": 5})
            code, err = _run_aggregate(repos, out)
            self.assertEqual(code, 1)
            self.assertIn("sushi", err)
            self.assertIn("25件 → 今回 5件", err)
            self.assertEqual(_read(out), before)  # 書き換えない

    def test_main_escape_hatches(self):
        for extra, env in ((("--allow-drop",), None), ((), "1")):
            with tempfile.TemporaryDirectory() as d:
                repos, out = os.path.join(d, "repos"), os.path.join(d, "products.json")
                _write_repos(repos, {"conbini": 40})
                self.assertEqual(_run_aggregate(repos, out)[0], 0)
                import shutil
                shutil.rmtree(repos)
                _write_repos(repos, {"conbini": 3})
                code, _err = _run_aggregate(repos, out, *extra, env=env)
                self.assertEqual(code, 0)
                self.assertEqual(len(json.loads(_read(out))["products"]), 3)


# ---------- 日付の範囲 ----------
class DateRangeTest(unittest.TestCase):
    TODAY = datetime.date(2026, 12, 5)

    def test_bounds(self):
        ok = date_range.launch_date_in_range
        self.assertTrue(ok("2020-01-01", self.TODAY))
        self.assertFalse(ok("2019-12-31", self.TODAY))
        self.assertTrue(ok((self.TODAY + datetime.timedelta(days=120)).isoformat(), self.TODAY))
        self.assertFalse(ok((self.TODAY + datetime.timedelta(days=121)).isoformat(), self.TODAY))
        self.assertFalse(ok("2099-12-31", self.TODAY))
        self.assertFalse(ok("2026-02-30", self.TODAY))
        self.assertFalse(ok(None, self.TODAY))

    def test_aggregate_drops_out_of_range(self):
        with tempfile.TemporaryDirectory() as d:
            _write_repos(d, {"conbini": 2})
            p = os.path.join(d, "conbini-pochi", "data", "products", "c1", "x.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"chain": "c1", "product_id": "x", "name": "未来すぎ", "launch_date": "2099-12-31"}, f, ensure_ascii=False)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                products, _stats = aggmod.aggregate(d, today=self.TODAY)
            self.assertEqual(len(products), 2)
            self.assertIn("1件 除外", err.getvalue())
            self.assertIn("未来すぎ", err.getvalue())

    def test_store_excludes_out_of_range(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "products.json")
            items = [_product(product_id="1"), _product(product_id="2", launch_date="2099-12-31"),
                     _product(product_id="3", launch_date="2019-01-01")]
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"generated_at": "2026-11-18T08:00:00+09:00", "products": items}, f)
            with contextlib.redirect_stdout(io.StringIO()):
                store = appmod.ProductStore(path)
            self.assertEqual([p["product_id"] for p in store.products], ["1"])


# ---------- sitemap の lastmod ----------
class LastmodTest(unittest.TestCase):
    TODAY = datetime.date(2026, 11, 18)  # テストの REFERENCE_DATE と同じ

    def _store(self, d, items, generated_at="2026-11-18T08:00:00+09:00"):
        path = os.path.join(d, "products.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"generated_at": generated_at, "products": items}, f, ensure_ascii=False)
        with contextlib.redirect_stdout(io.StringIO()):
            return appmod.ProductStore(path)

    def _items(self):
        return [_product(product_id="1", launch_date="2026-11-10"),
                _product(product_id="2", launch_date="2026-11-12", chain="lawson", chain_name="ローソン"),
                _product(product_id="3", launch_date="2026-11-30")]

    def test_first_run_initial_values(self):
        with tempfile.TemporaryDirectory() as d:
            st = appmod.next_lastmod_state(None, self._store(d, self._items()), self.TODAY)
            self.assertEqual(st["/"]["lastmod"], "2026-11-18")
            self.assertEqual(st["/date/2026-11-10/"]["lastmod"], "2026-11-10")
            self.assertEqual(st["/date/2026-11-30/"]["lastmod"], "2026-11-18")  # 未来日は今日で頭打ち
            self.assertEqual(st["/genre/conbini/"]["lastmod"], "2026-11-18")  # 最新の発売日 11-30 を今日で頭打ち
            self.assertEqual(st["/chain/conbini-lawson/"]["lastmod"], "2026-11-12")

    def test_same_fingerprint_keeps_date_changed_gets_today(self):
        with tempfile.TemporaryDirectory() as d:
            items = self._items()
            first = appmod.next_lastmod_state(None, self._store(d, items), self.TODAY)
            later = datetime.date(2026, 11, 19)
            items[0] = dict(items[0], price=999)  # 11-10 の商品だけ変更
            second = appmod.next_lastmod_state(first, self._store(d, items), later)
            self.assertEqual(second["/date/2026-11-10/"]["lastmod"], "2026-11-19")
            self.assertEqual(second["/date/2026-11-12/"]["lastmod"], first["/date/2026-11-12/"]["lastmod"])
            self.assertEqual(second["/chain/conbini-lawson/"]["lastmod"], "2026-11-12")
            self.assertEqual(second["/genre/conbini/"]["lastmod"], "2026-11-19")  # 含まれる商品が変わった

    def test_generated_at_alone_does_not_change(self):
        with tempfile.TemporaryDirectory() as d:
            items = self._items()
            first = appmod.next_lastmod_state(None, self._store(d, items), self.TODAY)
            store2 = self._store(d, items, generated_at="2026-11-19T08:00:00+09:00")
            second = appmod.next_lastmod_state(first, store2, self.TODAY)  # 同じ日に再実行
            self.assertEqual(first, second)
            # 日付ページ・ジャンル・チェーンは翌日になっても据え置き（トップだけ基準日が文言に入るので変わる）
            third = appmod.next_lastmod_state(first, store2, datetime.date(2026, 11, 20))
            for path in first:
                if path != "/":
                    self.assertEqual(third[path], first[path], path)
            self.assertEqual(third["/"]["lastmod"], "2026-11-20")

    def test_new_url_gets_today(self):
        with tempfile.TemporaryDirectory() as d:
            items = self._items()
            first = appmod.next_lastmod_state(None, self._store(d, items), self.TODAY)
            items.append(_product(product_id="9", launch_date="2026-11-05"))
            second = appmod.next_lastmod_state(first, self._store(d, items), datetime.date(2026, 11, 19))
            self.assertEqual(second["/date/2026-11-05/"]["lastmod"], "2026-11-19")

    def test_lastmod_for_floor_and_ceiling(self):
        state = {"/a/": {"hash": "x", "lastmod": "2026-01-01"}, "/b/": {"hash": "x", "lastmod": "2099-01-01"},
                 "/c/": {"hash": "x", "lastmod": "2026-11-18"}}
        today = datetime.date(2026, 12, 20)
        self.assertEqual(appmod.lastmod_for("/a/", state, today), appmod.PAGES_UPDATED)  # テンプレート変更日に引き上げ
        self.assertEqual(appmod.lastmod_for("/b/", state, today), "2026-12-20")  # 未来にしない
        self.assertEqual(appmod.lastmod_for("/zzz/", state, today), appmod.PAGES_UPDATED)  # 状態に無い
        self.assertEqual(appmod.lastmod_for("/zzz/", None, today), appmod.PAGES_UPDATED)

    def test_sitemap_route_has_no_future_dates(self):
        text = appmod.app.test_client().get("/sitemap.xml").get_data(as_text=True)
        import re
        mods = re.findall(r"<lastmod>([^<]+)</lastmod>", text)
        self.assertGreater(len(mods), 0)
        self.assertTrue(all(m <= appmod.reference_date().isoformat() for m in mods))

    def test_corrupt_state_file_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "lastmod.json")
            self.assertIsNone(appmod.load_lastmod_state(path))
            with open(path, "w") as f:
                f.write("[1,2")
            self.assertIsNone(appmod.load_lastmod_state(path))


def _store_from(products):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "products.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"generated_at": "2026-11-18", "products": products}, f)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            store = appmod.ProductStore(path)
    return store, out.getvalue()


def _item(**kw):
    base = {"name": "テスト商品", "launch_date": "2026-11-18", "url": "https://example.com/x",
            "site": "conbini", "site_name": "コンビニポチ", "chain": "seven", "chain_name": "セブン",
            "product_id": "1"}
    base.update(kw)
    return base


class ChainSlugTest(unittest.TestCase):
    def test_valid_slug(self):
        for ok in ("seven", "mcdonalds", "a-b", "A1"):
            self.assertTrue(appmod.is_valid_slug(ok), ok)
        for ng in ("", "a/b", "a b", "a\"><script>", "..", "セブン", None, 1, "a_b"):
            self.assertFalse(appmod.is_valid_slug(ng), repr(ng))

    def test_bad_chain_excluded_and_logged(self):
        store, log = _store_from([_item(), _item(chain='x"><b>', product_id="2"), _item(chain="../evil", product_id="3")])
        self.assertEqual(len(store.products), 1)
        self.assertEqual(list(store.chains), ["conbini-seven"])
        self.assertEqual(log.count("商品を除外しました"), 2)

    def test_chain_links_escape_key(self):
        saved = appmod.STORE.chains
        appmod.STORE.chains = {'conbini-a"b': {"site": "conbini", "chain": 'a"b', "chain_name": "x", "site_name": "y"}}
        try:
            html_out = appmod._chain_links()
        finally:
            appmod.STORE.chains = saved
        self.assertNotIn('a"b', html_out)
        self.assertIn("a&quot;b", html_out)

    def test_build_static_skips_invalid_chain(self):
        import build_static
        saved = appmod.STORE.chains
        appmod.STORE.chains = dict(saved)
        appmod.STORE.chains["conbini-../x"] = {"site": "conbini", "chain": "../x", "chain_name": "x", "site_name": "y"}
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                routes = build_static.collect_routes(appmod)
        finally:
            appmod.STORE.chains = saved
        self.assertFalse(any(".." in r for r in routes))


class ReviewUrlTest(unittest.TestCase):
    def test_non_http_review_url_dropped(self):
        for bad in ("javascript:alert(1)", "data:text/html,x", "//evil.example/", "ftp://x/y", ""):
            store, _ = _store_from([_item(review_url=bad)])
            self.assertIsNone(store.products[0]["review_url"], bad)

    def test_http_review_url_kept(self):
        for ok in ("https://netaful.jp/archives/1", "http://netaful.jp/archives/1"):
            store, _ = _store_from([_item(review_url=ok)])
            self.assertEqual(store.products[0]["review_url"], ok)


class CategoryIconMappingTest(unittest.TestCase):
    def _icon(self, site, category, name="テスト"):
        p = {"site": site, "category": category, "name": name}
        r = appmod._category_icon(p)
        return r and r[0]

    def test_new_category_mappings(self):
        cases = [("fastfood", "フェア バーガー", "burger"), ("fastfood", "フェア サイド", "sozai"),
                 ("fastfood", "その他のカレーメニュー", "curry"), ("fastfood", "ラーメン", "noodles"),
                 ("fastfood", "おつまみ", "sozai"), ("sushi", "サイドメニュー", "sozai"),
                 ("sushi", "デザート・ドリンク", "sweets"), ("cafe", "ベーカリー", "bread"),
                 ("cafe", "ホットサンド", "sandwich")]
        for site, cat, slug in cases:
            self.assertEqual(self._icon(site, cat), slug, (site, cat))

    def test_icon_files_exist(self):
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons", "cat")
        for site, m in appmod.CATEGORY_ICONS.items():
            for cat, slug in m.items():
                self.assertTrue(os.path.exists(os.path.join(base, slug + ".svg")), (site, cat, slug))

    def test_fastfood_without_category_is_guessed_from_name(self):
        self.assertEqual(self._icon("fastfood", None, "トムヤムクンらーめん"), "noodles")
        # 対応表にない汎用カテゴリーも名前で推定する（2026-12-17。ココイチ「期間/数量限定メニュー」が空だった）
        self.assertEqual(self._icon("fastfood", "期間/数量限定メニュー", "手仕込大きいとん勝つカレー"), "curry")
        self.assertEqual(self._icon("fastfood", "おすすめ", "ガリマヨチキンバーガー"), "sandwich")
        self.assertEqual(self._icon("conbini", "グラタン・ドリア", "3種きのこのマカロニグラタン"), "soup")
        self.assertEqual(self._icon("famires", None, "冬デニセット"), "other")


class CautionStripTest(unittest.TestCase):
    """説明文の抜粋から、アレルゲン・製造設備の注意書き（※の文）を取り除く（2026-12-05 オーナー決定）。"""

    def test_strips_allergen_caution(self):
        import app as appmod
        text = ("三元豚ロースとんかつにデミグラスソースをたっぷりとかけた丼です。"
                "※ロースカツは、えびやかに、小麦・卵・乳成分を含む原料を使用した設備で生産しています。"
                "※はちみつが含まれますので、1歳未満の乳児には、与えない様ご注意ください。")
        self.assertEqual(appmod._excerpt(text), "三元豚ロースとんかつにデミグラスソースをたっぷりとかけた丼です。")

    def test_keeps_other_notes(self):
        import app as appmod
        text = "国産小麦粉を使用したうどんです。※九州の販売はありません。"
        self.assertEqual(appmod._excerpt(text), text)

    def test_no_caution_in_rendered_pages(self):
        import app as appmod
        client = appmod.app.test_client()
        for d in appmod.STORE.dates:
            body = client.get("/date/%s/" % d).get_data(as_text=True)
            self.assertNotIn("を含む原料を使用した設備", body, d)
            self.assertNotIn("を含む製品も製造しています", body, d)


if __name__ == "__main__":
    unittest.main()
