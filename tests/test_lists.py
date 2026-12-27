import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"workbench"))
import lists


class Lists(unittest.TestCase):
    def test_sources(self):
        rows = lists.table("001\tABC\nABC\t001\n001\t\n")
        seen = lists.combine([lists.column(rows,i) for i in (0,1)])
        self.assertEqual(seen, {"001":["A1","A3","B2"],"ABC":["A2","B1"]})
        self.assertIn("A1、A3、B2",lists.report(seen)[1])

    def test_csv(self):
        rows = lists.table('id,title\n"001","a,b"\n\n02,c',True)
        self.assertEqual(lists.column(rows,0,True),[(2,"001"),(4,"02")])
        for bad in ('', 'a,b\nc', '"abc', 'a\0b'):
            with self.assertRaises(ValueError):
                lists.table(bad,True)
