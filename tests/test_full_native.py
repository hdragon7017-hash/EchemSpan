import unittest
from pathlib import Path
from unittest.mock import patch
import full_native
import compute_native
from full_cell import FullCycle, FullSample, full_points, _formation
from full_cell_plot import SamplePlot, metric_rows

class FullNativeTests(unittest.TestCase):
    def test_full_metrics_match_fallback(self):
        if compute_native._library() is None:
            self.skipTest('native DLL unavailable')
        for ids in ([3,4,5,6,7,8],[1,2,1,2,3,4]):
            for capacities in ([1.,.9,None,.75,.7,.68],[0.,None,1.,2.,1.,2.]):
                cycles=tuple(FullCycle(i, None if j==1 else (0. if j==2 else 1.1),d,
                                       [0.5,0.5,1.,1.,.5,.5][j], [1,1,2,2,3,3][j])
                             for j,(i,d) in enumerate(zip(ids,capacities)))
                sample=FullSample(Path('test'),cycles,None,None)
                plot=SamplePlot(sample,'sample',1.13,0,None,None,0)
                def results():
                    return (full_points(sample,0,1.13),_formation(cycles,True),_formation(cycles,False),
                            list(metric_rows([plot],rate=False)),list(metric_rows([plot],rate=True)))
                actual=results()
                with patch.object(full_native,'bind',return_value=None):
                    expected=results()
                self.assertEqual(actual,expected)

    def test_empty_and_unavailable(self):
        with patch.object(full_native,'bind',return_value=None):
            self.assertIsNone(full_native.ranges([(1,FullCycle(1,1,1,1,1))]))
        self.assertEqual(full_native.ranges(()),[])
        self.assertIsNone(full_native.retention([]))

    def test_recovery_after_different_current_and_unequal_windows(self):
        if compute_native._library() is None:
            self.skipTest("native DLL unavailable")
        blocks = [[(i, FullCycle(i, 1., q, current, code)) for i, q in enumerate(values)]
                  for code, (current, values) in enumerate([
                      (1., [1., 3., 5.]), (1.01, [1.]), (2., [2.]), (1., [None, 1., 2.])])]
        stats = full_native.rate_statistics(blocks, 10.)
        self.assertIsNone(stats[1][-1])
        self.assertEqual(stats[-1], (2, 150., 2, 75.))
        # Mixing widely separated magnitudes requires the original rational mean.
        blocks[0].append((3, FullCycle(3, 1., 1e-20, 1., 0)))
        self.assertIsNone(full_native.rate_statistics(blocks, 10.))
