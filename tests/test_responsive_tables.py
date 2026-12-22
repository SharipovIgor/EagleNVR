"""Static checks for proportional table groups and narrow-screen cards."""
from pathlib import Path
import re
import unittest


class ResponsiveTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[1]
        cls.css=(root/'eagle/app.css').read_text().split('/* Proportional tables:',1)[1]
        cls.js=(root/'eagle/workspaces.js').read_text()

    def test_all_groups_have_complete_percentages(self):
        groups={}
        for selector,index,width in re.findall(r'\.workspace (.+?) thead th:nth-child\((\d+)\)\{width:(\d+)%\}',self.css):
            groups.setdefault(selector,[]).append((int(index),int(width)))
        self.assertEqual(len(groups),13)
        expected={ '#config-discover table':6,'#config-registration table':7,
                   '#page-security #checksPane table':5,'#page-security .update-list table':5,
                   'table:has(>tbody#vlanRows)':5,'#page-account table.device-table':4,
                   'table:has(>tbody#healthRows)':7,'table:has(>tbody#diagRows)':5,
                   'table:has(>tbody#opsAlertRows)':7,'#alarmTable-rules table':5,
                   '#alarmTable-inbox table':6,'#alarmTable-records table':6,'#alarmTable-system table':5 }
        self.assertEqual(set(groups),set(expected))
        for selector,cols in groups.items():
            self.assertEqual([i for i,w in cols],list(range(1,expected[selector]+1)))
            self.assertEqual(sum(w for i,w in cols),100)

    def test_tables_have_bounded_fixed_layout_and_wrapping(self):
        self.assertIn('width:100%;max-width:100%;min-width:0',self.css)
        self.assertIn('white-space:normal;overflow-wrap:anywhere',self.css)
        self.assertIn('.workspace .alarm-scroll .alarm-table{min-width:0;width:100%;max-width:100%;table-layout:fixed}',self.css)
        self.assertIn('.workspace .alarm-scroll .alarm-detail-cell{min-width:0;max-width:none}',self.css)
        self.assertIn('.workspace #page-security .update-list td{width:auto}',self.css)
        self.assertLess(self.css.index('@media(min-width:761px)'),self.css.index('nth-child(1)'))
        self.assertIn('.table-head-trigger{min-width:0;max-width:100%',self.css)

    def test_phone_alarm_cards_keep_translated_labels_and_header_actions(self):
        mobile=self.css.split('@media(max-width:760px)',1)[1]
        self.assertIn('display:block;table-layout:auto',mobile)
        self.assertIn('grid-template-columns:32% minmax(0,1fr)',mobile)
        self.assertIn('content:attr(data-col)',mobile)
        self.assertIn('th.table-head-filterable{display:block',mobile)
        self.assertIn('td.dataset.col=labels[i]',self.js)


if __name__=='__main__':unittest.main()
