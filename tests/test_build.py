import gzip
import json
import re
import sys
import tempfile
import unittest
import zlib
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from build import build  # noqa: E402
from fetch import compact  # noqa: E402
from names import compatible, key, tokens  # noqa: E402

Y = date.today().year


def a(aid, name, insts, phys=None, orcid=""):
    return [aid, name, orcid, insts, insts if phys is None else phys]


class Names(unittest.TestCase):
    def test_turkish(self):
        self.assertEqual(key("Işkın, Menderes"), "menderes iskin")
        self.assertEqual(key("İLHAN YAVUZ"), key("Ilhan Yavuz"))
        self.assertTrue(compatible("A. D. Güçlü", "Alev Devrim Güçlü"))
        self.assertTrue(compatible("Devrim Guclu", "Alev Devrim Güçlü"))
        self.assertFalse(compatible("Ahmet Yılmaz", "Ayşe Yılmaz"))
        self.assertFalse(compatible("Ahmet Yılmaz", "Ahmet Yıldız"))


class Compact(unittest.TestCase):
    def work(self, raw, n=1):
        one = {"author": {"id": "https://openalex.org/A1", "display_name": "X Y"}, "institutions": [{"id": "https://openalex.org/I1", "display_name": "U"}],
               "affiliations": [{"raw_affiliation_string": raw, "institution_ids": ["https://openalex.org/I1"]}]}
        return {"id": "https://openalex.org/W1", "authorships": [one] * n}

    def test_institute_and_staff(self):
        w = self.work("Niels Bohr Institute")
        self.assertIsNone(compact(w, "I1", {}))
        self.assertEqual(compact(w, ["I1", "I9"], {}, re.compile("niels bohr", re.I))[5][0][4], ["I1"])
        w = self.work("Fen Fakültesi")
        w["authorships"][0]["author"]["display_name"] = "Zafer Koylu"
        self.assertIsNotNone(compact(w, "I1", {}, None, [tokens("M. Zafer Köylü"), tokens("Zafer Köylü")]))
        self.assertIsNone(compact(w, "I1", {}, None, [tokens("Zeki Köylü")]))

    def test_department(self):
        self.assertIsNotNone(compact(self.work("Fizik Bölümü, İTÜ"), "I1", {}))
        self.assertIsNone(compact(self.work("Kimya Bölümü, İTÜ"), "I1", {}))
        self.assertIsNone(compact(self.work("Dept. of Biophysics"), "I1", {}))
        self.assertIsNone(compact(self.work("Fizik Bölümü", 31), "I1", {}))


class Build(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        r = Path(self.t.name)
        (r / "d/works").mkdir(parents=True)
        uni = dict(id="u1", name="Bir", short="B", country="TR", rank=None, urap=None, aliases=[], head={"name": "Ali Can Er", "role": "Başkan", "source": "https://x"}, head_page=None,
                   staff=[{"name": "Ali Can Er", "title": "Prof."}, {"name": "Yayını Yok"}], staff_source=None, staff_note=None)
        (r / "c.json").write_text(json.dumps({"checked": "x", "ranking_source": "x", "turkey_source": "x", "universities": [uni]}))
        (r / "d/institutions.json").write_text(json.dumps({"u1": {"id": "I1"}}))
        works = [
            ["W1", "10/1", "A sufficiently long first title", Y, 1, [a("A1", "A. C. Er", ["I1"]), a("A2", "Bora Tan", ["I1"]), a("A3", "Cem Far", ["I2"])]],
            ["W2", "10/2", "A sufficiently long first title", Y, 0, [a("A1", "A. C. Er", ["I1"]), a("A2", "Bora Tan", ["I1"]), a("A3", "Cem Far", ["I2"])]],
            ["W3", "10/3", "Another title that is long enough", Y, 0, [a("A4", "Ali Can Er", ["I1"]), a("A3", "Cem Far", ["I2"])]],
            ["W4", "10/4", "Third title that is long enough", Y, 0, [a("A5", "Deniz Oz", ["I1"]), a("A3", "Cem Far", ["I2"])]],
            ["W5", "10/5", "Fourth title that is long enough", Y, 0, [a("A5", "Deniz Oz", ["I1"])]],
        ]
        with gzip.open(r / "d/works/u1.json.gz", "wt") as f:
            json.dump({"works": works, "names": {"I1": ["Bir U", "TR"], "I2": ["İki U", "US"]}}, f)
        build(r / "d", r / "c.json", r / "o")
        self.o = r / "o"

    def tearDown(self):
        self.t.cleanup()

    def person(self, i):
        return json.loads((self.o / f"p/{zlib.crc32(i.encode()) % 2048}.json").read_text())[i]

    def test_links(self):
        p = self.person("A1")
        self.assertEqual(p["name"], "Ali Can Er")       # A1 ile A4 aynı kişi
        self.assertEqual(p["oa"], ["A1", "A4"])
        self.assertEqual(p["n"], 2)                      # ön baskı ile dergi sürümü tek makale
        self.assertEqual([(c[1], c[3], c[5]) for c in p["contacts"]], [("Cem Far", 2, 0), ("Bora Tan", 1, 1)])
        self.assertEqual(p["near"], [["A5", 1]])
        self.assertEqual(p["profiles"][0]["head"], "Başkan")

    def test_institution(self):
        d = json.loads((self.o / "i/u1.json").read_text())
        self.assertEqual(d["head_pid"], "A1")
        self.assertEqual([(x[0], x[1]) for x in d["staff"]], [("A1", "Ali Can Er"), (None, "Yayını Yok")])
        self.assertEqual([x[1] for x in d["others"]], ["Deniz Oz"])


if __name__ == "__main__":
    unittest.main()
