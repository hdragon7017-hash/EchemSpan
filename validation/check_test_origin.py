"""Unit tests for the Origin style verifier without starting Origin COM."""
import unittest

import check_origin_style as check


class FakeOp:
    def __init__(self):
        self.width = 1500
        self.properties = {'font(Times New Roman)': 248, 'XB.font': 248, 'YL.font': 248,
                           'Legend.font': 248, 'layer.x2.thickness': 3}
        for axis in ('x', 'y'):
            for name, value in [('thickness', 3), ('label.pt', 25), ('label.bold', 1),
                                ('label.font', 248), ('ticklength', 8)]:
                self.properties[f'layer.{axis}.{name}'] = value

    def lt_float(self, name):
        return self.width if name == 'verifyWidth' else self.properties[name]


class Label:
    def __init__(self, text, x, y, size):
        self.text, self.x, self.y, self.size = text, x, y, size

    def get_float(self, name):
        return {'x': self.x, 'y': self.y, 'fsize': self.size}[name]


class Plot:
    color, symbol_kind, symbol_size, symbol_interior = (151, 180, 205), 20, 15, 8


class Layer:
    xlim, ylim = (0, 1, .2), (0, 1, .2)

    def __init__(self):
        self.labels = {'XB': Label(r'\b(Time (h))', .5, -.1313, 35),
                       'YL': Label(r'\b(Voltage (V))', -.14, .5, 35),
                       'Legend': Label('Sample', .2, .2, 25)}
        self.plots = [Plot()]

    def activate(self):
        pass

    def label(self, name):
        return self.labels.get(name)

    def plot_list(self):
        return self.plots

    def lt_exec(self, command):
        assert 'verifyPlot' in command


class Graph(list):
    def activate(self):
        pass


class Sheet:
    def __init__(self, cols):
        self.cols = cols

    def to_list(self, i):
        return self.cols[i]


class Verify(unittest.TestCase):
    def setUp(self):
        self.op, self.layer = FakeOp(), Layer()
        self.graph = Graph([self.layer])
        self.scene = dict(xlabel='Time (h)', ylabel='Voltage (V)', limits=[0, 1, 0, 1],
                          series=[dict(x=[0., .5, 1.], y=[1., .5, 0.], color='#97B4CD',
                                       marker='none', width=3)])

    def test_style_flags_wrong_font_colour_width_or_anchor(self):
        check.assert_style(self.op, self.graph, self.scene, 'tafel')
        self.op.properties['layer.x.label.font'] = 1
        with self.assertRaises(AssertionError):
            check.assert_style(self.op, self.graph, self.scene, 'tafel')
        self.op.properties['layer.x.label.font'] = 248
        self.layer.plots[0].color = (0, 0, 0)
        with self.assertRaises(AssertionError):
            check.assert_style(self.op, self.graph, self.scene, 'tafel')
        self.layer.plots[0].color = (151, 180, 205)
        self.op.width = 1499
        with self.assertRaises(AssertionError):
            check.assert_style(self.op, self.graph, self.scene, 'tafel')
        self.op.width = 1500
        self.layer.labels['YL'].x = -.3
        with self.assertRaises(AssertionError):
            check.assert_style(self.op, self.graph, self.scene, 'tafel')

    def test_scatter_flags_wrong_size(self):
        self.scene['series'][0].update(marker='circle', width=0, radius=7.5)
        check.assert_style(self.op, self.graph, self.scene, 'tafel')
        self.layer.plots[0].symbol_size = 7
        with self.assertRaises(AssertionError):
            check.assert_style(self.op, self.graph, self.scene, 'tafel')

    def test_measurement_changes_are_detected(self):
        sheet = Sheet([[0., .5, 1.], [1., .5, 0.]])
        check.assert_data(self.graph, sheet, self.scene, 'tafel')
        sheet.cols[1][1] = .6
        with self.assertRaises(AssertionError):
            check.assert_data(self.graph, sheet, self.scene, 'tafel')


if __name__ == '__main__':
    unittest.main()
