import unittest

import helpers
from plc_notebook.client import Client, stop_runtime
from plc_notebook.panel import Panel


class PanelTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        stop_runtime()

    def setUp(self):
        self.plc = self._testMethodName
        self.client = Client("panel test")
        self.addCleanup(self.client.close)
        self.client.call("download", name=self.plc, source=helpers.CONVEYOR, origins=[], cycle_ms=10, program="PLC_PRG")
        self.client.call("control", name=self.plc, action="stop")
        self.panel = Panel(self.client, self.plc)
        self.sent = []
        self.panel.table.send = self.sent.append

    def row(self, name):
        return next(r for r in self.panel.table.rows if r["name"] == name)

    def click(self, name, value, plc=None):
        self.panel._on_table(None, dict(type="write", plc=plc or self.plc, name=name, value=value, view="v", id=1), [])

    def test_checkbox_writes_and_stays_in_stop(self):
        self.click("StartBtn", True)
        self.assertTrue(self.row("StartBtn")["on"])
        self.assertEqual(self.sent, [dict(type="written", name="StartBtn", view="v", id=1)])
        self.client.call("control", name=self.plc, action="step", count=1)
        self.panel._do("snapshot")
        self.assertTrue(self.row("Motor")["on"])
        self.click("StartBtn", False)
        self.click("Motor", False)
        self.assertFalse(self.row("Motor")["on"])

    def test_click_for_another_plc_is_ignored(self):
        self.click("StartBtn", True, plc="Old")
        self.assertFalse(self.row("StartBtn")["on"])
        self.assertEqual(len(self.sent), 1)             # the box is released and shows the real value again


if __name__ == "__main__":
    unittest.main()
